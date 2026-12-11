"""Leaf Pydantic v2 schemas for clean-room campaign prose repetition diagnostics."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

ProseDiagnosticSeverity = Literal["low", "medium", "high"]
ProseDiagnosticsStatus = Literal["insufficient_data", "clean", "mild", "elevated"]
DiagnosticCategory = Literal["phrase", "mannerism", "opener", "diversity"]
ProseAutoSensitivity = Literal["gentle", "balanced", "strict"]
ProseHintSource = Literal["manual", "auto"]
ProseImpactVerdict = Literal["effective", "improving", "low_effect", "evaluating"]
ProseImpactStatus = Literal["active", "resolved", "cooldown", "snoozed"]


class RepeatedPhraseItem(BaseModel):
    """Recurring 2-to-4-word narrative phrase detected across recent branch turns."""

    phrase: str
    ngram_size: int = Field(..., ge=2, le=4)
    count: int = Field(..., ge=1)
    turn_count: int = Field(..., ge=1)
    turn_depths: list[int] = Field(default_factory=list)
    sample_snippet: str = ""
    severity: ProseDiagnosticSeverity
    hint_text: str


class MannerismHitItem(BaseModel):
    """Curated roleplay cliché or body-language tic family recurring across branch turns."""

    family_id: str
    family_label: str
    matched_variants: list[str] = Field(default_factory=list)
    count: int = Field(..., ge=1)
    turn_count: int = Field(..., ge=1)
    turn_depths: list[int] = Field(default_factory=list)
    speaker_names: list[str] = Field(default_factory=list)
    severity: ProseDiagnosticSeverity
    hint_text: str


class SentenceOpenerItem(BaseModel):
    """Overused narrative 2-word sentence opener across non-dialogue prose."""

    opener: str
    count: int = Field(..., ge=1)
    turn_count: int = Field(..., ge=1)
    share_pct: float = Field(..., ge=0.0, le=100.0)
    turn_depths: list[int] = Field(default_factory=list)
    severity: ProseDiagnosticSeverity
    hint_text: str


class CorrectiveHintItem(BaseModel):
    """Constructive ephemeral @narrator guidance suggestion ready to insert into the composer."""

    id: str
    category: DiagnosticCategory
    label: str
    hint_text: str
    severity: ProseDiagnosticSeverity
    target_term: str


class ProseAutoSnoozeRecord(BaseModel):
    """Per-campaign branch-anchored snooze silencing an Auto Mode pattern for N turns."""

    hint_id: str = Field(..., min_length=1, max_length=128)
    label: str = Field(default="", max_length=160)
    snoozed_at_depth: int = Field(..., ge=0)
    snooze_turns: int = Field(default=10, ge=1, le=50)


class AppliedProseHintRecord(BaseModel):
    """Structured attribution metadata for a diagnostic prose hint applied on a turn."""

    hint_id: str = Field(..., min_length=1, max_length=128)
    category: DiagnosticCategory
    target_term: str = Field(default="", max_length=160)
    label: str = Field(default="", max_length=160)
    hint_text: str = Field(default="", max_length=200)
    source: ProseHintSource = "manual"
    avoided_on_turn: bool | None = None
    scoped_actor_ids: list[Annotated[str, Field(max_length=128)]] = Field(
        default_factory=list,
        max_length=12,
    )


class AutoStagedProseHint(BaseModel):
    """Auto Mode corrective hint currently active for the next turn."""

    hint_id: str
    category: Literal["mannerism", "phrase", "opener"]
    label: str
    target_term: str
    hint_text: str
    severity: ProseDiagnosticSeverity
    trigger_reason: str
    guided_streak: int = Field(default=0, ge=0)
    scoped_actor_ids: list[str] = Field(default_factory=list)
    is_character_card_term: bool = False


class ProseTurnTrendPoint(BaseModel):
    """Per-turn repetition & guidance point across the diagnostic window."""

    turn_id: str
    depth_index: int = Field(..., ge=0)
    hit_count: int = Field(..., ge=0)
    rolling_mattr: float = Field(..., ge=0.0, le=1.0)
    has_manual_guidance: bool = False
    has_auto_guidance: bool = False
    applied_hint_ids: list[str] = Field(default_factory=list)
    avoided_hint_ids: list[str] = Field(default_factory=list)


class ProseFindingImpactItem(BaseModel):
    """Before/after effectiveness summary for an applied or monitored diagnostic hint."""

    hint_id: str
    category: DiagnosticCategory
    label: str
    target_term: str
    source: ProseHintSource
    status: ProseImpactStatus
    verdict: ProseImpactVerdict
    before_hits: int = Field(..., ge=0)
    before_turns: int = Field(..., ge=0)
    after_hits: int = Field(..., ge=0)
    after_turns: int = Field(..., ge=0)
    guided_turn_depths: list[int] = Field(default_factory=list)
    hit_while_guided_depths: list[int] = Field(default_factory=list)
    cooldown_remaining_turns: int = Field(default=0, ge=0)


class ProseVarietySummary(BaseModel):
    """Lightweight prose variety & Auto Mode summary attached to campaign bundles/deltas."""

    overall_status: ProseDiagnosticsStatus
    finding_count: int = Field(default=0, ge=0)
    analyzed_turn_count: int = Field(default=0, ge=0)
    lexical_diversity_mattr: float = Field(default=0.0, ge=0.0, le=1.0)
    auto_mode_enabled: bool = False
    auto_sensitivity: ProseAutoSensitivity = "balanced"
    active_auto_hints: list[AutoStagedProseHint] = Field(default_factory=list)
    cooldown_hint_ids: list[str] = Field(default_factory=list)
    snoozed_hint_ids: list[str] = Field(default_factory=list)


class ProseDiagnosticsResponse(BaseModel):
    """Clean-room repetition & variety report for a campaign branch window."""

    campaign_id: str
    leaf_turn_id: str | None = None
    window_requested: int = Field(..., ge=5, le=50)
    analyzed_turn_count: int = Field(..., ge=0)
    total_words: int = Field(..., ge=0)
    total_sentences: int = Field(..., ge=0)
    lexical_diversity_mattr: float = Field(..., ge=0.0, le=1.0)
    overall_status: ProseDiagnosticsStatus
    repeated_phrases: list[RepeatedPhraseItem] = Field(default_factory=list)
    mannerism_hits: list[MannerismHitItem] = Field(default_factory=list)
    sentence_openers: list[SentenceOpenerItem] = Field(default_factory=list)
    corrective_hints: list[CorrectiveHintItem] = Field(default_factory=list)
    window_turn_depths: list[int] = Field(default_factory=list)
    auto_mode_enabled: bool = False
    auto_sensitivity: ProseAutoSensitivity = "balanced"
    active_auto_hints: list[AutoStagedProseHint] = Field(default_factory=list)
    snoozed_hints: list[ProseAutoSnoozeRecord] = Field(default_factory=list)
    cooldown_hint_ids: list[str] = Field(default_factory=list)
    turn_trend: list[ProseTurnTrendPoint] = Field(default_factory=list)
    guidance_impacts: list[ProseFindingImpactItem] = Field(default_factory=list)
