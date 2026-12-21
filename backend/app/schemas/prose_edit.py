"""Leaf Pydantic schemas for manual turn prose editing and scoped mass search/replace."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.prose_diagnostics import ProseVarietySummary

ProseReplaceScope = Literal["working_memory", "all_unchaptered"]


class TurnProsePatchRecord(BaseModel):
    """Lightweight Fog-of-War-safe delta payload for a single turn's prose update."""

    turn_id: str
    campaign_id: str
    depth_index: int
    raw_prose: str
    original_raw_prose: str | None = None
    raw_prose_preview: str = ""


class TurnProseUpdateRequest(BaseModel):
    """Request body for editing a single turn's canonical raw prose in place."""

    raw_prose: str = Field(..., min_length=1, max_length=50000)


class TurnProseEditResponse(BaseModel):
    """Response for single-turn prose edit and revert mutations."""

    turn: TurnProsePatchRecord
    prose_variety_summary: ProseVarietySummary | None = None
    shared_branch_warning: str | None = None
    verbatim_reindexed: bool = True


class ProseReplacePreviewRequest(BaseModel):
    """Request body for a server-side dry-run literal search/replace preview."""

    search_text: str = Field(..., min_length=1, max_length=200)
    replace_text: str = Field(default="", max_length=500)
    scope: ProseReplaceScope = "working_memory"
    leaf_turn_id: str | None = None
    whole_word: bool = False
    case_sensitive: bool = False
    preserve_case: bool = True


class ProseReplaceDiffSnippet(BaseModel):
    """Compact before/after snippet centered on a single matched phrase occurrence."""

    before_prefix: str
    before_match: str
    before_suffix: str
    after_match: str


class ProseReplacePreviewTurn(BaseModel):
    """Dry-run match preview for one eligible unchaptered turn."""

    turn_id: str
    depth_index: int
    actor_name: str
    match_count: int
    current_raw_prose: str
    proposed_raw_prose: str
    snippets: list[ProseReplaceDiffSnippet] = Field(default_factory=list)
    would_become_empty: bool = False
    shared_branch_warning: str | None = None
    already_edited: bool = False


class ProseReplacePreviewResponse(BaseModel):
    """Response payload for scoped literal search/replace dry-run preview."""

    scope: ProseReplaceScope
    working_memory_turns_limit: int
    scanned_turn_count: int
    skipped_closed_chapter_count: int = 0
    skipped_synthetic_count: int = 0
    skipped_pending_count: int = 0
    total_match_count: int = 0
    matches: list[ProseReplacePreviewTurn] = Field(default_factory=list)


class ProseReplaceTurnEditItem(BaseModel):
    """Single turn mutation inside an atomic mass-replace apply batch."""

    turn_id: str
    expected_current_prose: str
    new_prose: str = Field(..., min_length=1, max_length=50000)


class ProseReplaceApplyRequest(BaseModel):
    """Request body for applying checked/overridden turns from a dry-run preview."""

    edits: list[ProseReplaceTurnEditItem] = Field(..., min_length=1, max_length=200)


class ProseReplaceUndoItem(BaseModel):
    """Exact pre-batch prose snapshot enabling lossless in-session Undo."""

    turn_id: str
    previous_raw_prose: str = Field(..., min_length=1, max_length=50000)
    previous_original_raw_prose: str | None = Field(default=None, max_length=50000)


class ProseReplaceApplyResponse(BaseModel):
    """Response payload returned after atomically applying a mass-replace batch."""

    updated_turns: list[TurnProsePatchRecord] = Field(default_factory=list)
    undo_snapshot: list[ProseReplaceUndoItem] = Field(default_factory=list)
    applied_count: int
    verbatim_reindexed: bool = True
    prose_variety_summary: ProseVarietySummary | None = None


class ProseReplaceUndoRequest(BaseModel):
    """Request body for restoring a previously returned mass-replace undo snapshot."""

    items: list[ProseReplaceUndoItem] = Field(..., min_length=1, max_length=200)


class ProseReplaceUndoResponse(BaseModel):
    """Response payload returned after atomically undoing a mass-replace batch."""

    updated_turns: list[TurnProsePatchRecord] = Field(default_factory=list)
    restored_count: int
    verbatim_reindexed: bool = True
    prose_variety_summary: ProseVarietySummary | None = None
