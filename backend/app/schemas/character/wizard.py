"""Character wizard pass outputs, extraction DTOs, and seed conversion."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.character.items_and_markup import _split_plan_steps, coerce_item_list
from app.schemas.character.records import (
    BaselinePsyche,
    CharacterWizardDraft,
    MemoryShard,
    VoiceAnchor,
)


class CharacterWizardSeed(BaseModel):
    """User-provided basic inputs for the 1.1 Character Creation Wizard."""

    name: str = Field(..., min_length=1, description="Character's name or alias.")
    archetype: str = Field(..., description="Brief concept, e.g. 'Burned-out cyber-surgeon turned bartender'.")
    role_in_story: str = Field(
        default="Key deuteragonist & confidant",
        description="How this character relates to the protagonist/user.",
    )
    personality_keywords: list[str] = Field(
        default_factory=list,
        description="3-5 adjectives or tropes.",
    )
    rough_notes: str = Field(
        default="",
        description="Optional freeform notes, physical details, secrets, or backstory ideas.",
    )
    world_id: str | None = Field(
        default=None,
        description="Optional world ID to ground the character in an existing setting.",
    )


class CharacterWizardPass1LLMOutput(BaseModel):
    """Pass 1 target: Core narrative identity, demographics, metric height, immutable anatomy, and gear."""

    name: str = Field(default="New Character")
    tagline: str = Field(default="", description="One-line evocative summary of the character.")
    character_bio: str = Field(
        default="",
        description="High-level narrative concept, background origin, public reputation, occupation, and role in world. Strictly exclude physical anatomy and clothing.",
    )
    species: str = Field(default="Human", description="Biological or mechanical origin.")
    sex: str = Field(default="", description="Biological sex or presentation ('Male', 'Female', 'Non-binary'). Never leave empty.")
    pronouns: str = Field(default="", description="Grammatical pronouns ('he/him', 'she/her', 'they/them'). Never leave empty.")
    age: str = Field(default="", description="Chronological or apparent age (e.g. '34', '52', '21'). Never leave empty.")
    build_and_height: str = Field(
        default="",
        description="Metric height ONLY calibrated to species, sex, and archetype (e.g. '182 cm', '168 cm', '194 cm'). STRICTLY EXCLUDE build, frame, or weight descriptors. Never leave empty.",
    )
    physical_appearance: str = Field(
        default="",
        description="Dedicated immutable physical appearance (facial features, hair, eyes, scars, permanent mods) strictly excluding clothing/held gear.",
    )
    distinctive_features: list[str] = Field(
        default_factory=list,
        description="Exactly 6 concise chips of concrete immutable physical markers: eyes, hair, skin, scars, tattoos, build, or anomalies. At least 1 chip MUST be unusual or quirky. STRICTLY NO CLOTHES OR GEAR.",
    )
    posture: str = Field(default="", description="Habitual physical stance and bearing.")
    mannerisms: list[str] = Field(
        default_factory=list,
        description="4 natural behavioral micro-actions and conversational tells (covering stress, guardedness, idle habit, and speech cadence, written directly without category labels).",
    )
    visual_aesthetic: str = Field(
        default="",
        description="High-level clothing style or dress vibe brief (e.g. 'practical weathered techwear', 'travel-worn boiled leather').",
    )
    equipped: list[str] = Field(
        default_factory=list,
        description="3-5 starting equipped clothing, armor, or wielded items strictly consistent with world genre. Each entry MUST be a single discrete object (1 upper body, 1 lower body, 1 footwear, 1 belt/accessory). Never join multiple items with 'and'.",
    )
    inventory: list[str] = Field(
        default_factory=list,
        description="2-4 starting carried tools, personal pocket items, or keepsakes strictly consistent with world genre. Each entry must be a single discrete object.",
    )
    tags: list[str] = Field(default_factory=list)


class CharacterWizardPass2LLMOutput(BaseModel):
    """Pass 2 target: Demeanor, aligned moral code & flaws, literary voice anchors, action plan, and episodic vector memories."""

    personality_traits: list[str] = Field(
        default_factory=list,
        description="4-6 high-level tropes, traits, or archetypal adjectives (chips).",
    )
    core_persona: str = Field(
        default="",
        description="High-signal, concise demeanor block (45-75 words, 2-4 crisp sentences) covering interpersonal attitude, social defense mechanisms, and conversational intent. Do NOT repeat personality_traits, communication_style, moral code, or physical traits.",
    )
    moral_code: list[str] = Field(
        default_factory=list,
        description="2-3 ethical boundaries or lines they will not cross, STRICTLY ALIGNED with their persona (e.g. a detached cynic has transactional boundaries, NOT generic heroic vows).",
    )
    quirks_flaws: list[str] = Field(
        default_factory=list,
        description="2-3 concrete behavioral flaws, vices, or neurotic habits.",
    )
    communication_style: list[str] = Field(
        default_factory=list,
        description="3-5 voice texture chips (e.g. ['clipped', 'monotone', 'dryly sarcastic', 'mid-Atlantic cadence']).",
    )
    voice_anchors: list[VoiceAnchor] = Field(
        default_factory=list,
        description="3 distinct action+dialogue examples ('Calm / Banter', 'Guarded / Under Pressure', 'Vulnerable / Urgent') stylistically grounded in prominent genre authors.",
    )
    starting_mood: str = Field(
        default="Calm & Composed",
        description="One of: 'Calm & Composed', 'Wary & Guarded', 'Melancholy & Subdued', 'Hostile & Tense', 'Uneasy & On-Edge', 'Warm & Receptive', 'Elated & Triumphant'.",
    )
    core_drive: str = Field(
        default="",
        description="One concise sentence capturing the character's underlying life motivation.",
    )
    core_fear: str = Field(
        default="",
        description="One concise sentence capturing the character's deep emotional or existential fear.",
    )
    default_want: str = Field(
        default="",
        description="One concise sentence capturing their immediate short-term objective right now, grounded in their bio and current predicament.",
    )
    default_plan: list[str] = Field(
        default_factory=list,
        description="2-3 concise tactical Turn 0 action steps (plain strings without bullet dashes; each element renders on its own line).",
    )
    default_objective_summary: str | None = Field(
        default=None,
        description="Optional 1-sentence multi-scene arc goal if the character starts mid-mission, else null.",
    )
    default_objective_deadline_cue: str | None = Field(
        default=None,
        description="Optional short in-world time/condition anchor for the arc objective (e.g. 'at daybreak'), else null.",
    )
    memory_shards: list[MemoryShard] = Field(
        default_factory=list,
        description="3-4 concrete episodic backstory memory shards (Who, What happened, Where, Consequence) with entity keywords for vector retrieval. Strictly avoid poetic or abstract scene painting.",
    )

    @field_validator("default_plan", mode="before")
    @classmethod
    def _coerce_default_plan(cls, v: Any) -> list[str]:
        return _split_plan_steps(v)


class CharacterWizardPass3LLMOutput(BaseModel):
    """Pass 3 target: Structured 3-beat Turn 0 opening scene and in-character greeting."""

    initial_message: str = Field(
        default="",
        description=(
            "Focused 3-beat Turn 0 scene (~90-140 words): "
            "(1) *Environment & immediate stakes* grounded in current situation, "
            "(2) *Quick visual character overview* & tell, "
            "(3) \"Intent-driven opening dialogue\" matching their predicament and voice anchors."
        ),
    )


class CharacterWizardLLMOutput(BaseModel):
    """LLM-only structured output target for character generation & SillyTavern distillation (keeps list[str] gear)."""

    name: str
    tagline: str = Field(description="One-line evocative summary of the character.")
    character_bio: str = Field(
        default="",
        description="High-level narrative concept, background origin, public reputation, occupation, and role. Strictly exclude physical anatomy, hair/eyes, scars, cyberware, clothing, or personality quirks.",
    )
    physical_appearance: str = Field(
        default="",
        description=(
            "Dedicated immutable physical appearance (build, facial features, hair, eyes, "
            "scars, permanent cyberware/augmentations) excluding temporary clothing or held items."
        ),
    )
    species: str = Field(default="Human", description="Biological or mechanical origin.")
    sex: str = Field(default="", description="Biological sex or presentation.")
    pronouns: str = Field(default="", description="Grammatical pronouns (e.g. he/him, she/her, they/them).")
    age: str = Field(default="", description="Chronological or apparent age.")
    build_and_height: str = Field(default="", description="Metric height ONLY (e.g. '182 cm'). Put physical build in distinctive_features.")
    distinctive_features: list[str] = Field(
        default_factory=list,
        description="Exactly 6 concise chips for concrete physical markers: eyes, hair, skin, scars, tattoos, or setting anomalies. At least 1 chip must be an unusual or quirky feature. STRICTLY NO CLOTHES OR GEAR.",
    )
    posture: str = Field(default="", description="Habitual physical stance and bearing (e.g. 'composed and alert').")
    mannerisms: list[str] = Field(
        default_factory=list,
        description="At least 4 behavioral micro-actions and conversational tells (e.g. 1 under pressure, 1 when guarded, 1 idle, 1 speech tic).",
    )
    modifications: list[str] = Field(default_factory=list, description="Cyberware, implants, tattoos, or scars (auto-merged into distinctive_features).")
    visual_aesthetic: str = Field(default="", description="General clothing style or dress vibe (e.g. 'practical weathered techwear').")
    personality_traits: list[str] = Field(default_factory=list, description="4-6 high-level tropes and traits (chips).")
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
    equipped: list[str] = Field(
        default_factory=list,
        description="Starting equipped attire, armor, cyberware, or wielded weapons consistent with world genre.",
    )
    inventory: list[str] = Field(
        default_factory=list,
        description="Starting carried inventory of tools, personal items, or stashed objects consistent with world genre.",
    )
    voice_anchors: list[VoiceAnchor] = Field(default_factory=list)
    baseline_psyche: BaselinePsyche
    memory_shards: list[MemoryShard] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    creator: str = Field(default="")
    creator_notes: str = Field(default="")

    @model_validator(mode="after")
    def _sync_bio_and_appearance(self) -> "CharacterWizardLLMOutput":
        if not self.character_bio and self.physical_appearance:
            self.character_bio = self.physical_appearance
        if self.modifications:
            seen = {f.lower() for f in self.distinctive_features}
            for m in self.modifications:
                if m.strip() and m.strip().lower() not in seen:
                    self.distinctive_features.append(m.strip())
                    seen.add(m.strip().lower())
        return self

    def to_draft(self) -> "CharacterWizardDraft":
        """Normalize '[Worn]'/'[Equipped]' string prefixes and convert to canonical CharacterWizardDraft."""
        raw_eq = [s.strip() for s in self.equipped if isinstance(s, str) and s.strip()]
        raw_inv = [s.strip() for s in self.inventory if isinstance(s, str) and s.strip()]
        if not raw_eq and raw_inv:
            separated_eq: list[str] = []
            separated_inv: list[str] = []
            for it in raw_inv:
                if re.match(r"^\[(?:worn|equipped)\]\s*", it, re.IGNORECASE):
                    cleaned = re.sub(r"^\[(?:worn|equipped)\]\s*", "", it, flags=re.IGNORECASE).strip()
                    if cleaned:
                        separated_eq.append(cleaned)
                else:
                    separated_inv.append(it)
            if separated_eq:
                raw_eq = separated_eq
                raw_inv = separated_inv
        resolved_bio = self.character_bio or self.physical_appearance
        merged_features = list(self.distinctive_features)
        if self.modifications:
            seen = {f.lower() for f in merged_features}
            for m in self.modifications:
                if m.strip() and m.strip().lower() not in seen:
                    merged_features.append(m.strip())
                    seen.add(m.strip().lower())
        return CharacterWizardDraft(
            name=self.name,
            tagline=self.tagline,
            character_bio=resolved_bio,
            physical_appearance="",
            species=self.species,
            sex=self.sex,
            pronouns=self.pronouns,
            age=self.age,
            build_and_height=self.build_and_height,
            distinctive_features=merged_features,
            posture=self.posture,
            mannerisms=list(self.mannerisms),
            modifications=[],
            visual_aesthetic=self.visual_aesthetic,
            personality_traits=list(self.personality_traits),
            core_persona=self.core_persona,
            moral_code=list(self.moral_code),
            quirks_flaws=list(self.quirks_flaws),
            communication_style=list(self.communication_style),
            initial_message=self.initial_message,
            equipped=coerce_item_list(raw_eq),
            inventory=coerce_item_list(raw_inv),
            voice_anchors=list(self.voice_anchors),
            baseline_psyche=self.baseline_psyche,
            memory_shards=list(self.memory_shards),
            tags=list(self.tags),
            creator=self.creator,
            creator_notes=self.creator_notes,
            unsupported_fields={},
        )


class CharacterFeatureExtractionRequest(BaseModel):
    character_bio: str
    existing_features: list[str] = Field(default_factory=list)


class CharacterFeatureExtractionResponse(BaseModel):
    extracted_features: list[str] = Field(default_factory=list)
    rewritten_bio: str


class CharacterPersonaExtractionRequest(BaseModel):
    core_persona: str
    existing_moral_code: list[str] = Field(default_factory=list)
    existing_quirks_flaws: list[str] = Field(default_factory=list)


class CharacterPersonaExtractionResponse(BaseModel):
    extracted_moral_code: list[str] = Field(default_factory=list)
    extracted_quirks_flaws: list[str] = Field(default_factory=list)
    rewritten_core_persona: str


class CharacterQuirksExtractionRequest(BaseModel):
    core_persona: str
    existing_quirks: list[str] = Field(default_factory=list)


class CharacterQuirksExtractionResponse(BaseModel):
    extracted_quirks: list[str] = Field(default_factory=list)
    rewritten_core_persona: str
