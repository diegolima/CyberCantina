"""Leaf schemas for slim campaign bundles, turn-tree summaries, and lazy endpoints."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TurnSpeakerDisplay(BaseModel):
    """Compact speaker display metadata retained on slimmed historical turns."""

    active_emotion: str = "default"
    outward_demeanor: str = ""
    mood_label: str = ""


class TurnTreeNodeSummary(BaseModel):
    """Lightweight per-node tree topology and preview summary for slim bundles."""

    id: str
    parent_turn_id: str | None = None
    depth_index: int
    actor_id: str
    pov_actor_id: str | None = None
    created_at: str
    is_bookmarked: bool = False
    user_note: str | None = None
    user_message_preview: str = ""
    raw_prose_preview: str = ""
    swipe_group_key: str = ""
    active_location_id: str = ""
    first_visit_location_title: str | None = None
    world_timestamp: str = ""
    notable_event_summary: str | None = None
    has_major_event: bool = False
    is_on_active_branch: bool = False


class CampaignTurnWindowMeta(BaseModel):
    """Metadata describing the loaded unchaptered tail window in slim bundles."""

    unchaptered_total_count: int = 0
    loaded_unchaptered_count: int = 0
    hidden_unchaptered_count: int = 0
    oldest_loaded_turn_id: str | None = None
    has_more_earlier: bool = False


class CharacterBondHistoryPoint(BaseModel):
    """Single turn relational snapshot point for on-demand bond history sparklines."""

    turn_id: str
    depth_index: int
    warmth: float
    trust: float
    respect: float
    power: float
    grievance: float
    obligation: float
    episodic_note: str = ""


class CharacterBondHistoryResponse(BaseModel):
    """Active-branch relational sparkline series keyed by target entity ID."""

    character_id: str
    series_by_target: dict[str, list[CharacterBondHistoryPoint]] = Field(
        default_factory=dict
    )
