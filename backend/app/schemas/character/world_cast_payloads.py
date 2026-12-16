"""World-bundled cast creation, import, and library copy payload schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.character.items_and_markup import (
    ItemInstance,
    PersonaLoreEntry,
    coerce_item_list,
)
from app.schemas.character.records import (
    BaselinePsyche,
    GalleryImage,
    MemoryShard,
    VoiceAnchor,
    normalize_address_aliases,
)
from app.schemas.party import CharacterDefaultRoutineSpec


class WorldCastCreatePayload(BaseModel):
    """Streamlined Quick-Edit or full payload for creating/updating a world-bundled character."""

    name: str = Field(..., min_length=1, max_length=120)
    tagline: str = Field(..., min_length=1, max_length=240)
    address_aliases: list[str] = Field(default_factory=list, max_length=20)
    core_persona: str = Field(..., min_length=1)
    voice_anchors: list[VoiceAnchor] = Field(default_factory=list)
    temperament_archetype: str | None = None
    baseline_psyche: BaselinePsyche | None = None
    default_starting_location_id: str | None = None
    default_routine: CharacterDefaultRoutineSpec | None = None
    species: str = "Human"
    sex: str = ""
    pronouns: str = ""
    age: str = ""
    age_is_secret: bool = False
    character_bio: str = ""
    build_and_height: str = ""
    distinctive_features: list[str] = Field(default_factory=list)
    posture: str = ""
    mannerisms: list[str] = Field(default_factory=list)
    visual_aesthetic: str = ""
    personality_traits: list[str] = Field(default_factory=list)
    moral_code: list[str] = Field(default_factory=list)
    quirks_flaws: list[str] = Field(default_factory=list)
    communication_style: list[str] = Field(default_factory=list)
    initial_message: str = ""
    equipped: list[ItemInstance] = Field(default_factory=list)
    inventory: list[ItemInstance] = Field(default_factory=list)
    memory_shards: list[MemoryShard] = Field(default_factory=list)
    lore_entries: list[PersonaLoreEntry] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    creator: str = ""
    creator_notes: str = ""
    portraits: dict[str, str] = Field(default_factory=dict)
    gallery: list[GalleryImage] = Field(default_factory=list)
    unsupported_fields: dict[str, Any] = Field(default_factory=dict)

    @field_validator("address_aliases", mode="before")
    @classmethod
    def _clean_aliases(cls, val: Any) -> list[str]:
        return normalize_address_aliases(val if isinstance(val, (list, tuple)) else [])

    @field_validator("default_starting_location_id", mode="before")
    @classmethod
    def _clean_loc_id(cls, val: Any) -> str | None:
        if val is None:
            return None
        trimmed = str(val).strip()
        return trimmed or None

    @field_validator("equipped", mode="before")
    @classmethod
    def _coerce_equipped_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, strict_artifact_link=True, default_is_secret=False)

    @field_validator("inventory", mode="before")
    @classmethod
    def _coerce_inventory_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, strict_artifact_link=True, default_is_secret=True)

    @staticmethod
    def default_psyche_fields(tagline: str) -> dict[str, str]:
        """Return default motivational text fields derived from a character's tagline."""
        clean_tagline = tagline.strip() or "Supporting Local"
        return {
            "core_drive": clean_tagline,
            "core_fear": "Losing footing or failing in their role",
            "default_want": f"Handle what unfolds ({clean_tagline})",
            "default_plan": "Respond naturally in keeping with their role and temperament.",
        }

    @model_validator(mode="before")
    @classmethod
    def _fill_partial_baseline_psyche(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw_psyche = data.get("baseline_psyche")
        if not isinstance(raw_psyche, dict):
            return data
        defaults = cls.default_psyche_fields(str(data.get("tagline") or ""))
        psyche = dict(raw_psyche)
        for field, fallback in defaults.items():
            if not str(psyche.get(field) or "").strip():
                psyche[field] = fallback
        return {**data, "baseline_psyche": psyche}


class WorldCastImportFromLibraryRequest(BaseModel):
    """Clone a library character into a world's bundled cast."""

    source_character_id: str = Field(..., min_length=1)


class CopyToLibraryRequest(BaseModel):
    """Clone a world-bundled character into the user's top-level Characters library."""

    name: str | None = Field(default=None, max_length=120)
    clear_world_link: bool = False
