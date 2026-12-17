"""User persona, knowledge visibility, and dynamic state schemas."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from app.schemas.character import (
    BaselinePsyche,
    GalleryImage,
    ItemFlag,
    PersonaLoreEntry,
    VALID_ITEM_FLAGS,
    sanitize_character_markup,
    strip_item_location_affixes,
)
from app.schemas.physical import (
    PhysicalStance as PhysicalStance,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.spatial_links import (
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
)
from app.schemas.unsupported import sanitize_unsupported_fields_dict

DisclosureDetectionMode = Literal["llm_intent", "token_matching", "hybrid"]


def normalize_persona_item_key(raw: str) -> str:
    """Normalize item name for stable deterministic ID derivation."""
    cleaned = strip_item_location_affixes((raw or "").lower())
    return cleaned or re.sub(r"\s+", " ", (raw or "").strip().lower()) or "item"


def deterministic_persona_item_id(name: str) -> str:
    """Generate deterministic item ID from normalized name."""
    norm = normalize_persona_item_key(name)
    digest = hashlib.sha1(norm.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
    return f"item_{digest}"


class PersonaItemInstance(BaseModel):
    """An item owned by the persona (equipped or carried in inventory)."""

    id: str = Field(
        default="",
        description="Stable item identifier (deterministic hash if omitted).",
    )
    name: str = Field(..., min_length=1, max_length=160)
    note: str = Field(
        default="",
        max_length=300,
        description="Sensory details, function, or secret properties.",
    )
    directives: str = Field(
        default="",
        max_length=300,
        description="Authorial NPC handling instructions preserved across transfers (dormant while player-held).",
    )
    flags: list[ItemFlag] = Field(default_factory=list)
    lore_id: str | None = Field(
        default=None,
        description="Linked World LoreNode ID if flagged as a world artifact.",
    )
    is_secret: bool = Field(
        default=True,
        description="Whether this item is concealed from characters until revealed.",
    )
    trigger_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords that reveal this item when typed in the user prompt or mentioned in gossip.",
    )
    unlocks_links: list[MovementLinkOverride] = Field(
        default_factory=list,
        max_length=32,
        description="Directed or bidirectional blocked links unlocked while holding this item.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_input(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if isinstance(data, str):
            clean = re.sub(r"\s+", " ", data.strip())[:160]
            if not clean:
                raise ValueError("Item name cannot be empty.")
            return {
                "id": deterministic_persona_item_id(clean),
                "name": clean,
                "note": "",
                "directives": "",
                "flags": [],
                "lore_id": None,
                "is_secret": True,
                "trigger_keywords": [clean.lower()],
            }
        if isinstance(data, dict):
            raw_name = re.sub(r"\s+", " ", str(data.get("name") or "").strip())[:160]
            if not raw_name:
                raise ValueError("Item name cannot be empty.")
            item_id = str(data.get("id") or "").strip() or deterministic_persona_item_id(raw_name)
            raw_note = re.sub(r"\s+", " ", str(data.get("note") or "").strip())[:300]
            raw_directives = sanitize_character_markup(
                str(data.get("directives") or "").strip(), single_line=True
            )[:300]
            raw_lore = str(data.get("lore_id") or "").strip() or None
            raw_flags_val = data.get("flags")
            raw_flags = raw_flags_val if isinstance(raw_flags_val, list) else []
            dedup_flags: list[str] = []
            for flag in raw_flags:
                if isinstance(flag, str):
                    fc = flag.strip().lower()
                    if fc in VALID_ITEM_FLAGS and fc not in dedup_flags:
                        dedup_flags.append(fc)
            kws = data.get("trigger_keywords")
            if not isinstance(kws, list):
                kws = [raw_name.lower()]
            raw_links = data.get("unlocks_links")
            return {
                **data,
                "id": item_id,
                "name": raw_name,
                "note": raw_note,
                "directives": raw_directives,
                "flags": dedup_flags,
                "lore_id": raw_lore,
                "trigger_keywords": [str(k).strip().lower() for k in kws if str(k).strip()],
                "unlocks_links": raw_links if isinstance(raw_links, list) else [],
            }
        return data

    @model_validator(mode="after")
    def _normalize_flag_invariants(self) -> PersonaItemInstance:
        if not self.id or not self.id.strip():
            self.id = deterministic_persona_item_id(self.name)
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


def _sanitize_profile_str_list(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        clean = sanitize_character_markup(str(raw or ""), single_line=True)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


class PersonaAutonomousProfile(BaseModel):
    """Optional AI-autonomy personality & CARE baseline for user Personas when handed over."""

    baseline_psyche: BaselinePsyche
    core_persona: str = Field(
        default="",
        description="Core demeanor and inner personality when controlled by AI.",
    )
    communication_style: list[str] = Field(
        default_factory=list,
        description="Concise speaking cadence, diction, and dialogue mannerisms.",
    )
    personality_traits: list[str] = Field(
        default_factory=list,
        description="Optional personality adjectives/traits.",
    )
    moral_code: list[str] = Field(
        default_factory=list,
        description="Optional ethical lines and values.",
    )
    quirks_flaws: list[str] = Field(
        default_factory=list,
        description="Optional behavioral habits, blind spots, and flaws.",
    )

    @model_validator(mode="after")
    def _sanitize_fields(self) -> PersonaAutonomousProfile:
        self.core_persona = sanitize_character_markup(self.core_persona or "")
        self.communication_style = _sanitize_profile_str_list(self.communication_style)
        self.personality_traits = _sanitize_profile_str_list(self.personality_traits)
        self.moral_code = _sanitize_profile_str_list(self.moral_code)
        self.quirks_flaws = _sanitize_profile_str_list(self.quirks_flaws)
        return self


def has_minimum_autonomous_profile(profile: PersonaAutonomousProfile | None) -> bool:
    """Return True if profile satisfies minimum requirements to switch away from a Persona."""
    if profile is None or profile.baseline_psyche is None:
        return False
    if not (profile.core_persona or "").strip():
        return False
    return any(bool(s.strip()) for s in profile.communication_style)


class PersonaKnowledgeProvenance(BaseModel):
    """Tracks how an NPC learned a piece of player knowledge."""

    unlocked_at_turn_id: str
    learned_from: str = Field(description="'player' or character_id of the gossiping NPC.")
    display_label: str | None = Field(
        default=None,
        max_length=200,
        description="Snapshot display label captured at unlock time (e.g., 'Item: Brass Key') for fallback if the item is later removed.",
    )


class PersonaRecord(BaseModel):
    """Stored player persona profile (used for both master template and campaign baseline)."""

    id: str
    owner_id: str
    name: str = Field(..., min_length=1, max_length=100)
    tagline: str = Field(
        default="",
        max_length=200,
        description="One-line quick-reference summary for the player.",
    )
    species: str = Field(default="Human", description="Biological or mechanical heritage.")
    age: str | None = None
    age_is_secret: bool = Field(
        default=True,
        description="Default True. If True, locked until user mentions or introduces age.",
    )
    sex: str = Field(default="", description="Biological sex or presentation.")
    pronouns: str = Field(default="", description="Grammatical pronouns (e.g. he/him, she/her, they/them).")
    persona_bio: str = Field(
        default="",
        description="High-level narrative concept, role, occupation, and background concept.",
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Keywords and tags for categorization and search.",
    )
    build_and_height: str = Field(
        default="",
        description="Metric height (e.g. '180 cm'). Put physical build in distinctive_features.",
    )
    distinctive_features: list[str] = Field(
        default_factory=list,
        description="Discrete physical traits: hair, eyes, scars, tattoos, build, augmentations.",
    )
    physical_appearance: str = Field(
        default="",
        description="Legacy fallback anatomy block if build_and_height and distinctive_features are empty.",
    )
    equipped: list[PersonaItemInstance] = Field(
        default_factory=list,
        description="Visible garments and wielded weapons. Default is_secret: False.",
    )
    inventory: list[PersonaItemInstance] = Field(
        default_factory=list,
        description="Concealed carried items. Default is_secret: True.",
    )
    lore_entries: list[PersonaLoreEntry] = Field(
        default_factory=list,
        description="Secret background facets. Default is_secret: True.",
    )
    portrait_url: str | None = Field(
        default=None,
        description="Optional primary square portrait URL.",
    )
    gallery: list[GalleryImage] = Field(
        default_factory=list,
        description="Optional photo album images.",
    )
    unsupported_fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Read-only deprecated or unrecognized future .zcc attributes excluded from LLM prompts.",
    )
    autonomous_profile: PersonaAutonomousProfile | None = Field(
        default=None,
        description="Optional CARE baseline and autonomous demeanor used when handed over to AI control.",
    )
    created_at: str
    updated_at: str


LEGACY_DEPRECATED_PERSONA_KEYS: frozenset[str] = frozenset({"physical_appearance"})
CANONICAL_PERSONA_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "owner_id",
        "name",
        "tagline",
        "species",
        "age",
        "age_is_secret",
        "sex",
        "pronouns",
        "persona_bio",
        "tags",
        "build_and_height",
        "distinctive_features",
        "equipped",
        "inventory",
        "lore_entries",
        "portrait_url",
        "gallery",
        "unsupported_fields",
        "autonomous_profile",
        "created_at",
        "updated_at",
    }
)


def sanitize_persona_unsupported_fields(
    raw: Any,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate and bound arbitrary extension/legacy keys in persona unsupported_fields."""
    return sanitize_unsupported_fields_dict(
        raw,
        blocked_keys=CANONICAL_PERSONA_RECORD_KEYS,
        strict=strict,
    )


def canonicalize_persona_legacy_fields(
    *,
    persona_bio: str,
    physical_appearance: str,
    unsupported_fields: dict[str, Any] | None,
    strict: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Move non-duplicate legacy physical_appearance into unsupported_fields and clear the old column."""
    clean_unsupported = sanitize_persona_unsupported_fields(unsupported_fields, strict=strict)
    bio_norm = (persona_bio or "").strip()
    phys_norm = (physical_appearance or "").strip()
    if phys_norm and phys_norm != bio_norm and "physical_appearance" not in clean_unsupported:
        clean_unsupported["physical_appearance"] = phys_norm
    return "", sanitize_persona_unsupported_fields(clean_unsupported, strict=strict)


DEFAULT_PERSONA_NAME = "User"
DEFAULT_PERSONA_ID = "persona_default_user"


def default_persona_id_for_user(user_id: str) -> str:
    """Return the deterministic persona ID for a user's default persona."""
    return f"persona_default_{user_id}"


def is_default_persona_id(persona_id: str) -> bool:
    """Check if a persona ID belongs to a default persona."""
    return persona_id.startswith("persona_default_") or persona_id == DEFAULT_PERSONA_ID


def get_default_persona(owner_id: str = "default_user") -> PersonaRecord:
    """Return the hard-coded default persona with blank attributes and named 'User' for a specific owner."""
    resolved_owner = owner_id or "default_user"
    p_id = default_persona_id_for_user(resolved_owner)
    return PersonaRecord(
        id=p_id,
        owner_id=resolved_owner,
        name=DEFAULT_PERSONA_NAME,
        tagline="",
        species="Human",
        age=None,
        age_is_secret=False,
        sex="",
        pronouns="",
        persona_bio="",
        tags=[],
        build_and_height="",
        distinctive_features=[],
        physical_appearance="",
        equipped=[],
        inventory=[],
        lore_entries=[],
        portrait_url=None,
        gallery=[],
        unsupported_fields={},
        created_at="2025-01-01T00:00:00Z",
        updated_at="2025-01-01T00:00:00Z",
    )


class PersonaCreatePayload(BaseModel):
    """Payload to create a new persona in the master gallery."""

    name: str = Field(..., min_length=1, max_length=100)
    tagline: str = Field(default="", max_length=200)
    species: str = "Human"
    age: str | None = None
    age_is_secret: bool = True
    sex: str = ""
    pronouns: str = ""
    persona_bio: str = ""
    tags: list[str] = Field(default_factory=list)
    build_and_height: str = ""
    distinctive_features: list[str] = Field(default_factory=list)
    physical_appearance: str = ""
    equipped: list[PersonaItemInstance] = Field(default_factory=list)
    inventory: list[PersonaItemInstance] = Field(default_factory=list)
    lore_entries: list[PersonaLoreEntry] = Field(default_factory=list)
    portrait_url: str | None = None
    gallery: list[GalleryImage] = Field(default_factory=list)
    unsupported_fields: dict[str, Any] = Field(default_factory=dict)
    autonomous_profile: PersonaAutonomousProfile | None = None


class PersonaUpdatePayload(BaseModel):
    """Payload to update an existing persona in the master gallery."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    tagline: str | None = Field(default=None, max_length=200)
    species: str | None = None
    age: str | None = None
    age_is_secret: bool | None = None
    sex: str | None = None
    pronouns: str | None = None
    persona_bio: str | None = None
    tags: list[str] | None = None
    build_and_height: str | None = None
    distinctive_features: list[str] | None = None
    physical_appearance: str | None = None
    equipped: list[PersonaItemInstance] | None = None
    inventory: list[PersonaItemInstance] | None = None
    lore_entries: list[PersonaLoreEntry] | None = None
    unsupported_fields: dict[str, Any] | None = None
    autonomous_profile: PersonaAutonomousProfile | None = None


class PersonaTurnStateSnapshot(BaseModel):
    """Turn-indexed mutable inventory and physical state of the player character."""

    turn_id: str
    equipped: list[PersonaItemInstance] = Field(default_factory=list)
    inventory: list[PersonaItemInstance] = Field(default_factory=list)
    physical_stance: PhysicalStance = Field(default="unspecified")
    physical_context: str = Field(default="")
    player_bypass_blocked_links: list[MovementLinkOverride] = Field(
        default_factory=list,
        max_length=64,
        description="Standing non-item player clearances across blocked links on this branch.",
    )

    @field_validator("physical_stance", mode="before")
    @classmethod
    def _coerce_physical_stance(cls, val: Any) -> PhysicalStance:
        return normalize_physical_stance(val)

    @field_validator("physical_context", mode="before")
    @classmethod
    def _coerce_physical_context(cls, val: Any) -> str:
        return sanitize_physical_context(val)

    @model_validator(mode="after")
    def _normalize_bypass_links(self) -> PersonaTurnStateSnapshot:
        self.player_bypass_blocked_links = _dedupe_schema_link_overrides(
            self.player_bypass_blocked_links
        )[:64]
        return self
