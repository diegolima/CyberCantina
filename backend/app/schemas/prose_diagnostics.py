"""Leaf Pydantic v2 schemas for clean-room campaign prose repetition diagnostics."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ProseDiagnosticSeverity = Literal["low", "medium", "high"]
ProseDiagnosticsStatus = Literal["insufficient_data", "clean", "mild", "elevated"]
DiagnosticCategory = Literal["phrase", "mannerism", "opener", "diversity"]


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
