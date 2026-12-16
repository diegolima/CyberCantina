"""Canonical character records, objectives, memory shards, and update payloads."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.affective import TemperamentConfig, WorldviewProfile
from app.schemas.party import CharacterDefaultRoutineSpec
from app.schemas.character.items_and_markup import (
    ItemInstance,
    MemoryOrigin,
    MemorySignificance,
    coerce_item_list,
    sanitize_character_markup,
)
from app.schemas.seed import SeedUpdateInfo
from app.schemas.unsupported import sanitize_unsupported_fields_dict


class VoiceAnchor(BaseModel):
    """Few-shot dialogue and action anchor demonstrating character cadence."""

    context: str = Field(
        description="Situational or emotional context, e.g. 'Calm / Banter', 'Cornered / Hostile', 'Vulnerable'."
    )
    snippet: str = Field(
        description="1-3 sentences of sample action and dialogue showing exact voice and mannerisms."
    )


class CharacterObjective(BaseModel):
    """Multi-scene strategic arc objective bridging core_drive and immediate active_want."""

    summary: str = Field(
        ...,
        min_length=1,
        max_length=240,
        description="Concise 1-sentence multi-scene arc goal.",
    )
    deadline_cue: str | None = Field(
        default=None,
        max_length=80,
        description="Optional short in-world time or condition anchor (e.g. 'at daybreak').",
    )
    set_at_turn_depth: int | None = Field(
        default=None,
        ge=0,
        description="Branch turn depth when this objective was set (None for static seeds).",
    )

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, v: Any) -> str:
        clean = sanitize_character_markup(str(v or ""), single_line=True)[:240].strip()
        if not clean:
            raise ValueError("Arc objective summary cannot be empty.")
        return clean

    @field_validator("deadline_cue", mode="before")
    @classmethod
    def _clean_deadline(cls, v: Any) -> str | None:
        if v is None:
            return None
        clean = sanitize_character_markup(str(v), single_line=True)[:80].strip()
        return clean or None

    @classmethod
    def from_raw(cls, raw: Any) -> CharacterObjective | None:
        """Coerce None | str | dict | CharacterObjective safely, returning None on blank payloads."""
        if raw is None:
            return None
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, str):
            clean = sanitize_character_markup(raw, single_line=True)[:240].strip()
            return cls(summary=clean) if clean else None
        if isinstance(raw, dict):
            raw_summary = sanitize_character_markup(str(raw.get("summary") or ""), single_line=True)[:240].strip()
            if not raw_summary:
                return None
            raw_dl = raw.get("deadline_cue")
            raw_depth = raw.get("set_at_turn_depth")
            depth_val: int | None = None
            if raw_depth is not None and raw_depth != "":
                try:
                    depth_val = max(0, int(raw_depth))
                except (TypeError, ValueError):
                    depth_val = None
            return cls(
                summary=raw_summary,
                deadline_cue=raw_dl,
                set_at_turn_depth=depth_val,
            )
        return None

    def format_prompt_text(self) -> str:
        """Format summary plus optional deadline cue for prompt or detail lines."""
        if self.deadline_cue:
            return f"{self.summary} [Deadline/Condition: {self.deadline_cue}]"
        return self.summary


class CharacterObjectiveOverrideRequest(BaseModel):
    """GM Mode request payload to override or clear a character's active arc objective."""

    summary: str | None = Field(default=None, max_length=240)
    deadline_cue: str | None = Field(default=None, max_length=80)
    clear: bool = Field(default=False)

    @model_validator(mode="after")
    def _normalize_override(self) -> CharacterObjectiveOverrideRequest:
        clean_sum = (
            sanitize_character_markup(self.summary, single_line=True)[:240].strip()
            if self.summary
            else ""
        )
        clean_dl = (
            sanitize_character_markup(self.deadline_cue, single_line=True)[:80].strip()
            if self.deadline_cue
            else None
        )
        if self.clear or not clean_sum:
            self.clear = True
            self.summary = None
            self.deadline_cue = None
        else:
            self.clear = False
            self.summary = clean_sum
            self.deadline_cue = clean_dl or None
        return self


class BaselinePsyche(BaseModel):
    """Initial psychological and motivational profile for a character."""

    mood_label: str = Field(default="Wary but composed")
    valence: float = Field(
        default=0.0,
        ge=-1.0,
        le=1.0,
        description="Emotional valence from -1.0 (distressed/hostile) to +1.0 (elated/warm).",
    )
    arousal: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        description="Emotional activation/intensity from 0.0 (calm/lethargic) to 1.0 (panicked/furious).",
    )
    core_drive: str = Field(description="Deep long-term motivation guiding the character's life.")
    core_fear: str = Field(description="What the character most dreads losing or facing.")
    default_want: str = Field(description="Immediate scene-level desire at the start of the story.")
    default_plan: str = Field(description="Initial actionable approach to achieving their want.")
    default_objective: CharacterObjective | None = Field(
        default=None,
        description="Optional starting multi-scene arc objective (seeded into Turn 0 when present).",
    )
    initial_worldview: WorldviewProfile = Field(
        default_factory=WorldviewProfile,
        description="Starting Layer 1 existential priors (benevolence, belonging, agency).",
    )
    temperament: TemperamentConfig = Field(
        default_factory=TemperamentConfig,
        description="Gottman & Kalman psychological temperament preset and dynamics tuning.",
    )

    @field_validator("default_objective", mode="before")
    @classmethod
    def _coerce_default_objective(cls, val: Any) -> CharacterObjective | None:
        obj = CharacterObjective.from_raw(val)
        if obj is None:
            return None
        return obj.model_copy(update={"set_at_turn_depth": None})


class MemoryShard(BaseModel):
    """Atomic backstory or episodic/personal memory seeded into the character's vector store."""

    id: str | None = Field(
        default=None,
        description="Optional stable identifier for branch tracking, promotion, or superseding.",
    )
    title: str = Field(description="Short label for the memory shard.")
    content: str = Field(
        description="Self-contained 2-4 sentence memory written from an objective or personal perspective."
    )
    keywords: list[str] = Field(default_factory=list, description="Entity names and triggers.")
    emotional_weight: float = Field(default=0.7, ge=0.0, le=1.0)
    origin: MemoryOrigin = Field(
        default="backstory",
        description="Origin tier: 'backstory', 'clerk_ephemeral', 'clerk_promoted', or 'compacted'.",
    )
    significance: MemorySignificance | None = Field(
        default=None,
        description="Personal significance category when extracted or compacted by the Clerk.",
    )
    anchor_turn_id: str | None = Field(
        default=None,
        description="Turn ID where this memory was formed (for branch-safe filtering).",
    )
    created_at_depth: int | None = Field(
        default=None,
        description="Turn depth index when this memory was created (for 40-turn compaction tracking).",
    )
    superseded_at_turn_id: str | None = Field(
        default=None,
        description="Legacy scalar turn ID where this ephemeral memory was superseded or compacted.",
    )
    superseded_at_turn_ids: list[str] = Field(
        default_factory=list,
        description="Branch-safe list of turn IDs where this memory shard was superseded or compacted.",
    )


def merge_superseded_turn_ids(
    scalar_id: str | None,
    id_list: Sequence[str] | None = None,
) -> list[str]:
    """Combine legacy scalar and list supersession turn IDs into a deduplicated ordered list."""
    merged: list[str] = []
    seen: set[str] = set()
    candidates: list[str] = []
    if isinstance(scalar_id, str) and scalar_id.strip():
        candidates.append(scalar_id.strip())
    if id_list:
        for tid in id_list:
            if isinstance(tid, str) and tid.strip():
                candidates.append(tid.strip())
    for tid in candidates:
        if tid not in seen:
            seen.add(tid)
            merged.append(tid)
    return merged


class GalleryImage(BaseModel):
    """Photo album asset item for a character."""

    id: str = Field(description="Unique identifier for the gallery image.")
    url: str = Field(description="URL or endpoint path to retrieve the image.")
    caption: str = Field(default="", description="Optional caption or title for the image.")
    created_at: str = Field(description="ISO 8601 timestamp when the image was uploaded.")
    is_public: bool = Field(default=False, description="True when backed by a shared built-in asset.")
    video_asset_id: str | None = Field(default=None, description="Asset ID of the 1:1 linked video, if any.")
    video_url: str | None = Field(default=None, description="Endpoint path to stream the linked video, if any.")
    video_mime_type: str | None = Field(default=None, description="MIME type of the linked video (video/mp4 or video/webm).")
    video_byte_size: int | None = Field(default=None, description="Size in bytes of the linked video file.")


LEGACY_DEPRECATED_CHARACTER_KEYS: frozenset[str] = frozenset(
    {"physical_appearance", "modifications"}
)


CANONICAL_CHARACTER_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "world_id",
        "character_scope",
        "origin_campaign_id",
        "address_aliases",
        "default_starting_location_id",
        "default_routine",
        "pending_deletion",
        "version",
        "created_at",
        "name",
        "tagline",
        "character_bio",
        "species",
        "sex",
        "pronouns",
        "age",
        "build_and_height",
        "distinctive_features",
        "posture",
        "mannerisms",
        "visual_aesthetic",
        "personality_traits",
        "core_persona",
        "moral_code",
        "quirks_flaws",
        "communication_style",
        "initial_message",
        "equipped",
        "inventory",
        "voice_anchors",
        "baseline_psyche",
        "memory_shards",
        "tags",
        "creator",
        "creator_notes",
        "portraits",
        "gallery",
        "unsupported_fields",
        "seed_update",
    }
)


def sanitize_unsupported_fields(
    raw: Any,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate and bound arbitrary extension/legacy keys in character unsupported_fields."""
    return sanitize_unsupported_fields_dict(
        raw,
        blocked_keys=CANONICAL_CHARACTER_RECORD_KEYS,
        strict=strict,
    )


def canonicalize_legacy_fields_into_unsupported(
    *,
    character_bio: str,
    physical_appearance: str,
    modifications: Sequence[str],
    unsupported_fields: dict[str, Any] | None,
) -> tuple[str, list[str], dict[str, Any]]:
    """Move non-empty legacy fields into unsupported_fields (omitting bio duplicates) and clear old columns."""
    clean_unsupported = sanitize_unsupported_fields(unsupported_fields, strict=False)
    bio_norm = (character_bio or "").strip()
    phys_norm = (physical_appearance or "").strip()

    if phys_norm and phys_norm != bio_norm and "physical_appearance" not in clean_unsupported:
        clean_unsupported["physical_appearance"] = phys_norm

    clean_mods = [m.strip() for m in modifications if isinstance(m, str) and m.strip()]
    if clean_mods and "modifications" not in clean_unsupported:
        clean_unsupported["modifications"] = clean_mods

    return "", [], sanitize_unsupported_fields(clean_unsupported, strict=False)


CharacterScope = Literal["library", "world_bundled"]


def normalize_address_aliases(raw_aliases: Sequence[Any] | None) -> list[str]:
    """Sanitize, deduplicate (case-insensitive), and cap character address_aliases."""
    if not raw_aliases:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_aliases:
        if not isinstance(raw, str):
            continue
        clean = sanitize_character_markup(raw, single_line=True)[:40].strip()
        if not clean:
            continue
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(clean)
        if len(out) >= 20:
            break
    return out


class _CharacterFieldsBase(BaseModel):
    """Shared persisted & draft character attributes with pure markup sanitization (no cross-field mutation)."""

    name: str
    address_aliases: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Optional role/nickname aliases used to address this character in scene (e.g. 'bartender', 'doc').",
    )
    default_starting_location_id: str | None = Field(
        default=None,
        description="Optional base Character Starting Location ID within the character's linked world.",
    )
    default_routine: CharacterDefaultRoutineSpec | None = Field(
        default=None,
        description="Optional pre-populated Mode 2 daily/weekly routine bound to the character's linked world.",
    )
    tagline: str = Field(description="One-line evocative summary of the character.")
    character_bio: str = Field(
        default="",
        description="High-level narrative concept, background origin, public reputation, occupation, and role. Strictly exclude physical anatomy, hair/eyes, scars, cyberware, clothing, or personality quirks.",
    )
    physical_appearance: str = Field(
        default="",
        description=(
            "Deprecated legacy physical appearance field retained strictly for backward-compatible reads."
        ),
    )
    species: str = Field(default="Human", description="Biological or mechanical origin.")
    sex: str = Field(default="", description="Biological sex or presentation.")
    pronouns: str = Field(default="", description="Grammatical pronouns (e.g. he/him, she/her, they/them).")
    age: str = Field(default="", description="Chronological or apparent age.")
    build_and_height: str = Field(default="", description="Metric height ONLY (e.g. '182 cm'). Put physical build in distinctive_features.")
    distinctive_features: list[str] = Field(
        default_factory=list,
        description="3-6 concise chips for concrete physical markers: eyes, hair, skin, scars, tattoos, or setting anomalies.",
    )
    posture: str = Field(default="", description="Habitual physical stance and bearing (e.g. 'composed and alert').")
    mannerisms: list[str] = Field(
        default_factory=list,
        description="2-3 behavioral micro-actions and conversational tells (e.g. ['fidgets with signet ring when pressured']).",
    )
    modifications: list[str] = Field(
        default_factory=list,
        description="Deprecated legacy modifications field retained strictly for backward-compatible reads.",
    )
    visual_aesthetic: str = Field(default="", description="General clothing style or dress vibe (e.g. 'practical weathered techwear').")
    personality_traits: list[str] = Field(default_factory=list, description="3-5 high-level tropes and traits (chips).")
    core_persona: str = Field(
        description=(
            "High-signal, concise demeanor block (45-75 words, 2-4 crisp sentences) covering "
            "interpersonal attitude, social defense mechanisms, and conversational intent. "
            "Strictly exclude items in personality_traits, communication_style, moral_code, quirks_flaws, and physical traits."
        )
    )
    moral_code: list[str] = Field(
        default_factory=list,
        description="2-3 ethical boundaries or lines the character will not cross (e.g. ['never harms non-combatants']).",
    )
    quirks_flaws: list[str] = Field(
        default_factory=list,
        description="2-3 concrete behavioral flaws, vices, or neurotic habits (e.g. ['chain smoker under stress']).",
    )
    communication_style: list[str] = Field(
        default_factory=list,
        description="3-5 voice texture chips (e.g. ['clipped', 'monotone', 'dryly sarcastic']).",
    )
    initial_message: str = Field(
        default="",
        description=(
            "Default Turn 0 opening scene narrative prose and in-character greeting "
            "(actions in *italics*, spoken dialogue in \"quotes\")."
        ),
    )
    equipped: list[ItemInstance] = Field(
        default_factory=list,
        description="Starting equipped attire, armor, cyberware, or wielded weapons.",
    )
    inventory: list[ItemInstance] = Field(
        default_factory=list,
        description="Starting carried inventory of tools, personal items, or stashed objects.",
    )
    voice_anchors: list[VoiceAnchor] = Field(default_factory=list)
    baseline_psyche: BaselinePsyche
    memory_shards: list[MemoryShard] = Field(default_factory=list)
    tags: list[str] = Field(
        default_factory=list,
        description="Optional categorization tags for filtering, grouping, and card export.",
    )
    creator: str = Field(
        default="",
        description="Optional author name, handle, or contact string for card export and SillyTavern compatibility.",
    )
    creator_notes: str = Field(
        default="",
        description="Optional built-in usage/roleplay guidance or scenario notes from the creator.",
    )
    portraits: dict[str, str] = Field(
        default_factory=dict,
        description="Map of emotional expression (e.g. 'default', 'happy') to media asset URL.",
    )
    gallery: list[GalleryImage] = Field(
        default_factory=list,
        description="List of uploaded photo album image assets.",
    )
    unsupported_fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Read-only deprecated or unrecognized future .zcc attributes excluded from LLM prompts.",
    )

    @field_validator("default_starting_location_id", mode="before")
    @classmethod
    def _normalize_default_starting_location_id(cls, val: Any) -> str | None:
        if val is None:
            return None
        if isinstance(val, str):
            trimmed = val.strip()
            return trimmed or None
        return str(val).strip() or None

    @field_validator("equipped", "inventory", mode="before")
    @classmethod
    def _coerce_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val)

    @model_validator(mode="after")
    def _sanitize_markup_fields(self) -> _CharacterFieldsBase:
        for field_name in (
            "name",
            "tagline",
            "species",
            "sex",
            "pronouns",
            "age",
            "build_and_height",
            "posture",
            "visual_aesthetic",
            "creator",
        ):
            val = getattr(self, field_name, "")
            if val:
                setattr(self, field_name, sanitize_character_markup(val, single_line=True))

        for field_name in (
            "character_bio",
            "physical_appearance",
            "core_persona",
            "creator_notes",
        ):
            val = getattr(self, field_name, "")
            if val:
                setattr(self, field_name, sanitize_character_markup(val))

        if self.initial_message:
            self.initial_message = sanitize_character_markup(
                self.initial_message, preserve_italics=True
            )

        for list_field in (
            "distinctive_features",
            "mannerisms",
            "modifications",
            "personality_traits",
            "moral_code",
            "quirks_flaws",
            "communication_style",
            "tags",
        ):
            raw_list = getattr(self, list_field, [])
            if raw_list:
                cleaned_list = [
                    s
                    for s in (
                        sanitize_character_markup(x, single_line=True)
                        for x in raw_list
                        if isinstance(x, str)
                    )
                    if s
                ]
                setattr(self, list_field, cleaned_list)

        self.address_aliases = normalize_address_aliases(self.address_aliases)

        for va in self.voice_anchors:
            va.context = sanitize_character_markup(va.context, single_line=True)
            va.snippet = sanitize_character_markup(va.snippet, preserve_italics=True)

        if self.baseline_psyche:
            bp = self.baseline_psyche
            bp.mood_label = sanitize_character_markup(bp.mood_label, single_line=True)
            bp.core_drive = sanitize_character_markup(bp.core_drive, single_line=True)
            bp.core_fear = sanitize_character_markup(bp.core_fear, single_line=True)
            bp.default_want = sanitize_character_markup(bp.default_want, single_line=True)
            bp.default_plan = sanitize_character_markup(bp.default_plan)
            if bp.default_objective is not None:
                bp.default_objective = CharacterObjective.from_raw(
                    {
                        "summary": bp.default_objective.summary,
                        "deadline_cue": bp.default_objective.deadline_cue,
                        "set_at_turn_depth": None,
                    }
                )

        for ms in self.memory_shards:
            ms.title = sanitize_character_markup(ms.title, single_line=True)
            ms.content = sanitize_character_markup(ms.content)
            ms.keywords = [
                k
                for k in (
                    sanitize_character_markup(kw, single_line=True)
                    for kw in ms.keywords
                )
                if k
            ]

        for item in (*self.equipped, *self.inventory):
            item.name = sanitize_character_markup(item.name, single_line=True)
            item.note = sanitize_character_markup(item.note, single_line=True)

        self.unsupported_fields = sanitize_unsupported_fields(
            self.unsupported_fields, strict=False
        )
        return self


class CharacterWizardDraft(_CharacterFieldsBase):
    """Structured character draft produced by the Character Wizard or .zcc import."""

    @model_validator(mode="after")
    def _normalize_draft_fields(self) -> CharacterWizardDraft:
        if (
            self.physical_appearance.strip()
            and self.physical_appearance.strip() == self.character_bio.strip()
        ):
            self.physical_appearance = ""
        return self


class CharacterRecord(_CharacterFieldsBase):
    """Persisted character entity in SQLite."""

    id: str
    world_id: str | None = None
    character_scope: CharacterScope = "library"
    origin_campaign_id: str | None = None
    pending_deletion: bool = False
    version: int = Field(
        default=1,
        description="Monotonically increasing version counter.",
    )
    created_at: str
    seed_update: SeedUpdateInfo | None = Field(
        default=None,
        description="Library-only showcase seed update availability metadata (excluded from .zcc exports and campaigns).",
    )

    @model_validator(mode="after")
    def _clear_unlinked_default_routine(self) -> CharacterRecord:
        if self.character_scope == "world_bundled" and not (self.world_id and str(self.world_id).strip()):
            raise ValueError("world_bundled characters require a non-null world_id.")
        if self.origin_campaign_id is not None:
            clean_origin = str(self.origin_campaign_id).strip() or None
            self.origin_campaign_id = clean_origin
            if clean_origin is not None and self.character_scope != "world_bundled":
                raise ValueError("origin_campaign_id is only allowed when character_scope == 'world_bundled'.")
        if not (self.world_id and str(self.world_id).strip()):
            self.default_routine = None
        return self


class CharacterSeedUpdateResponse(BaseModel):
    """Response payload after updating a seeded character (optionally preserving a custom copy)."""

    updated_character: CharacterRecord
    preserved_copy: CharacterRecord | None = None


class CharacterVersionSummary(BaseModel):
    """Version metadata entry for historical inspection."""

    id: str
    character_id: str
    version: int
    created_at: str


class CharacterUpdatePayload(CharacterWizardDraft):
    """Payload for updating a character (in-place if unused, or silently forked if used by a campaign)."""

    world_id: str | None = None

    @field_validator("default_starting_location_id", mode="before")
    @classmethod
    def _normalize_default_starting_location_id(cls, val: Any) -> str | None:
        if val is None:
            return None
        if isinstance(val, str):
            trimmed = val.strip()
            return trimmed or None
        return str(val).strip() or None

    @field_validator("equipped", "inventory", mode="before")
    @classmethod
    def _coerce_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, strict_artifact_link=True)

    @model_validator(mode="after")
    def _clear_explicitly_unlinked_routine(self) -> CharacterUpdatePayload:
        if "world_id" in self.model_fields_set and not (self.world_id and str(self.world_id).strip()):
            self.default_routine = None
        return self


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

    @field_validator("equipped", "inventory", mode="before")
    @classmethod
    def _coerce_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, strict_artifact_link=True)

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
