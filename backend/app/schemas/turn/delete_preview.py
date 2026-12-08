"""Schemas for Branch Graph subtree deletion previews and execution requests."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TurnDeleteScope = Literal["subtree", "branch"]


class TurnDeleteBookmarkSummary(BaseModel):
    """Bookmarked turn metadata surfaced in a subtree deletion warning."""

    turn_id: str
    depth_index: int
    user_note: str = ""
    notable_event_summary: str = ""


class TurnDeleteBlockingChapter(BaseModel):
    """Closed campaign chapter intersecting a proposed turn deletion subtree."""

    chapter_id: str
    title: str
    start_turn_depth: int
    end_turn_depth: int
    end_turn_id: str
    user_edited: bool = False
    is_on_active_timeline: bool = False


class TurnDeletePreviewResponse(BaseModel):
    """Server-computed blast-radius breakdown for deleting a turn subtree or branch."""

    target_turn_id: str
    effective_root_turn_id: str
    effective_root_depth: int
    surviving_parent_turn_id: str
    surviving_parent_depth: int
    scope: TurnDeleteScope
    can_prune_whole_branch: bool
    prune_branch_root_turn_id: str | None = None
    prune_branch_root_depth: int | None = None
    can_delete: bool
    total_turn_count: int
    visible_turn_count: int
    hidden_swipe_count: int
    active_branch_turn_count: int
    alternate_branch_turn_count: int
    affects_active_timeline: bool
    rollback_target_turn_id: str | None = None
    rollback_target_depth: int | None = None
    removed_tip_count: int
    removed_alternate_tip_count: int
    deleted_turn_ids: list[str] = Field(default_factory=list)
    bookmarked_turns: list[TurnDeleteBookmarkSummary] = Field(default_factory=list)
    blocking_chapters: list[TurnDeleteBlockingChapter] = Field(default_factory=list)
    major_event_count: int = 0
    improvised_location_count: int = 0
    improvised_lore_count: int = 0
    gm_message_count: int = 0
    episodic_chunk_count: int = 0


class TurnSubtreeDeleteRequest(BaseModel):
    """Request body for executing a Branch Graph subtree or alternate-branch deletion."""

    scope: TurnDeleteScope = "subtree"
    include_anchored_swipes: bool = True
