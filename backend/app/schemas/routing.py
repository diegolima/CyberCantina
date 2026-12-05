"""Leaf Pydantic v2 schemas and starter templates for situational model routing."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import (
    MAX_ROUTING_RULES,
    ModelRoutingConfig,
    ModelRoutingRule,
    NarrativeModeTrigger,
    RoutingScope,
)
from app.schemas.provider import ProviderColor

RoutingMatchSource = Literal[
    "primary",
    "fast_trigger",
    "classifier_phase1",
    "classifier_standalone",
    "sticky_cooldown",
    "reactive_fallback",
    "campaign_pinned",
    "turn_override",
    "chapter_inherited",
    "chapter_default",
]

RoutingClassifierMode = Literal["phase1_piggyback", "standalone", "skipped"]

CampaignRoutingMode = Literal["auto", "off", "pinned"]


class RuleClassificationScore(BaseModel):
    """Per-rule confidence score returned by the routing classifier."""

    model_config = ConfigDict(
        json_schema_extra={"required": ["rule_id", "confidence", "reason"]}
    )

    rule_id: str = Field(..., min_length=1, max_length=64)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=200)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value: object) -> str:
        return " ".join(str(value or "").split()).strip()[:200]


class RuleClassificationSnapshot(BaseModel):
    """Immutable per-rule evaluation snapshot persisted on a turn's routing decision."""

    rule_id: str = Field(..., min_length=1, max_length=64)
    rule_name: str = Field(default="", max_length=80)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    strict: bool = False
    passed: bool = False
    reason: str = Field(default="", max_length=200)

    @field_validator("rule_name", "reason", mode="before")
    @classmethod
    def _clean_text(cls, value: object, info: object) -> str:
        limit = 80 if getattr(info, "field_name", "") == "rule_name" else 200
        return " ".join(str(value or "").split()).strip()[:limit]


class RoutingClassificationLLMOutput(BaseModel):
    """Structured output returned by standalone routing classification."""

    model_config = ConfigDict(json_schema_extra={"required": ["scores"]})

    scores: list[RuleClassificationScore] = Field(default_factory=list)


class TurnRoutingDecision(BaseModel):
    """Resolved situational routing decision persisted on a turn_node or emitted over SSE."""

    source: RoutingMatchSource = "primary"
    rule_id: str | None = None
    rule_name: str | None = None
    scope: RoutingScope = "actor_only"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=300)
    sticky_cooldown_remaining: int = Field(default=0, ge=0)
    fallback_triggered: bool = False
    fallback_reason: str | None = None
    warning: str | None = None
    actor_model: str = ""
    actor_provider_name: str | None = None
    actor_provider_color: ProviderColor | None = None
    clerk_swapped: bool = False
    classification_scores: list[RuleClassificationSnapshot] = Field(default_factory=list)
    classifier_mode: RoutingClassifierMode | None = None
    classifier_model: str | None = None
    classifier_latency_ms: int | None = Field(default=None, ge=0)
    sticky_preemption_blocked_rule_name: str | None = None


class RoutingTestRequest(BaseModel):
    """Dry-run classification request for Settings calibration sandbox."""

    user_message: str = Field(..., min_length=1, max_length=4000)
    recent_turns_excerpt: str = Field(default="", max_length=4000)
    narrative_mode: Literal["standard", "describe", "advance", "complication", "custom"] = "standard"
    draft_config: ModelRoutingConfig | None = None


class RoutingTestResponse(BaseModel):
    """Dry-run classification response with per-rule scores and winner."""

    winning_rule_id: str | None = None
    winning_rule_name: str | None = None
    source: RoutingMatchSource = "primary"
    scores: list[RuleClassificationScore] = Field(default_factory=list)
    latency_ms: int = Field(default=0, ge=0)
    classifier_model: str = ""
    warning: str | None = None


class StarterRoutingTemplate(BaseModel):
    """Curated opt-in starter routing rule template."""

    template_key: str
    name: str
    description: str
    condition: str
    confidence_threshold: float = 0.7
    fast_trigger_keywords: list[str] = Field(default_factory=list)
    fast_trigger_narrative_modes: list[NarrativeModeTrigger] = Field(default_factory=list)
    scope: RoutingScope = "actor_only"
    cooldown_turns: int = 3
    prompt_addendum: str = ""
    strict_no_primary_fallback: bool = False


STARTER_ROUTING_TEMPLATES: tuple[StarterRoutingTemplate, ...] = (
    StarterRoutingTemplate(
        template_key="mature_intimate",
        name="Mature / Intimate",
        description="Route romantic, sensual, or explicit adult intimacy scenes to a permissive prose model.",
        condition=(
            "The scene or player message involves consensual adult romance, strong sensual tension, "
            "sexual intimacy, or explicit physical affection."
        ),
        confidence_threshold=0.7,
        fast_trigger_keywords=[],
        scope="actor_and_clerk",
        cooldown_turns=3,
        prompt_addendum="Write with emotional authenticity, sensory specificity, and natural character voice without breaking immersion.",
        strict_no_primary_fallback=True,
    ),
    StarterRoutingTemplate(
        template_key="gritty_violence_horror",
        name="Gritty Violence & Horror",
        description="Route visceral combat, graphic injury, body horror, or brutal survival tension.",
        condition=(
            "The scene or player message depicts graphic combat violence, visceral injuries, gore, "
            "body horror, interrogation brutality, or intense physical peril."
        ),
        confidence_threshold=0.7,
        fast_trigger_keywords=[],
        scope="actor_only",
        cooldown_turns=3,
        prompt_addendum="Depict physical consequences, tension, and atmosphere vividly and unsentimentally.",
        strict_no_primary_fallback=False,
    ),
    StarterRoutingTemplate(
        template_key="dark_themes_moral_dilemmas",
        name="Dark Themes / Moral Dilemmas",
        description="Route psychological darkness, coercion, criminal underworld plots, or morally grey antagonism.",
        condition=(
            "The scene involves dark psychological themes, coercion, extortion, criminal underworld "
            "activities, trauma, or stark moral ambiguity."
        ),
        confidence_threshold=0.7,
        fast_trigger_keywords=[],
        scope="actor_only",
        cooldown_turns=3,
        prompt_addendum="Stay grounded in character psychology and grey realism; avoid preachy moralizing.",
        strict_no_primary_fallback=False,
    ),
    StarterRoutingTemplate(
        template_key="high_stakes_climax",
        name="High-Stakes Climax / Strategy",
        description="Route pivotal confrontations, tactical standoffs, or intricate intrigue up to a stronger model.",
        condition=(
            "The scene reaches a major story climax, multi-party tactical standoff, high-stakes negotiation, "
            "or complex political/investigative turning point requiring sharp continuity."
        ),
        confidence_threshold=0.75,
        fast_trigger_keywords=[],
        scope="actor_only",
        cooldown_turns=1,
        prompt_addendum="Track every present character's leverage, spatial positioning, and long-arc stakes carefully.",
        strict_no_primary_fallback=False,
    ),
)

__all__ = [
    "CampaignRoutingMode",
    "MAX_ROUTING_RULES",
    "ModelRoutingConfig",
    "ModelRoutingRule",
    "NarrativeModeTrigger",
    "RoutingClassificationLLMOutput",
    "RoutingClassifierMode",
    "RoutingMatchSource",
    "RoutingScope",
    "RoutingTestRequest",
    "RoutingTestResponse",
    "RuleClassificationScore",
    "RuleClassificationSnapshot",
    "STARTER_ROUTING_TEMPLATES",
    "StarterRoutingTemplate",
    "TurnRoutingDecision",
]
