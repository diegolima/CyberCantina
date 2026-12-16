"""Schemas for saving an active campaign's evolved world state to the World Library."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.world.records import WorldRecord

CampaignSaveWorldMode = Literal["save_as", "update_existing"]
CampaignSaveWorldDisabledReason = Literal["seeded_world", "frozen_cow", "not_owner"]


class CampaignSaveWorldCounts(BaseModel):
    """Entity counts in the active branch world snapshot (spoiler-masked when GM Mode is off)."""

    locations: int = 0
    containers: int = 0
    edges: int = 0
    lore_nodes: int = 0
    props: int = 0
    major_events: int = 0


class CampaignSaveWorldDelta(BaseModel):
    """Delta relative to the campaign's base world (spoiler-masked when GM Mode is off)."""

    locations_added: int = 0
    locations_removed: int = 0
    containers_added: int = 0
    edges_added: int = 0
    edges_removed: int = 0
    lore_added: int = 0
    lore_removed: int = 0
    props_added_or_edited: int = 0


class CampaignSaveWorldLinkedCharSummary(BaseModel):
    """Active library character linked to the source world."""

    id: str
    name: str


class CampaignSaveWorldBrokenArtifactLink(BaseModel):
    """Library character item whose artifact lore_id would be unlinked by an update."""

    character_id: str
    character_name: str
    item_name: str
    artifact_title: str


class CampaignSaveWorldUpdateImpact(BaseModel):
    """Impact summary shown before confirming Update Existing World."""

    linked_characters: list[CampaignSaveWorldLinkedCharSummary] = Field(default_factory=list)
    other_campaigns_count: int = 0
    broken_artifact_links: list[CampaignSaveWorldBrokenArtifactLink] = Field(default_factory=list)


class CampaignSaveWorldFutureHistoryCounts(BaseModel):
    """Count of dated history entries excluded by the starting-clock cutoff per toggle state."""

    base_clock_without_major: int = 0
    base_clock_with_major: int = 0
    current_clock_without_major: int = 0
    current_clock_with_major: int = 0


class CampaignSaveWorldBranchLockChange(BaseModel):
    """Single directed edge whose runtime branch lock differs from its base `is_blocked` state."""

    edge_id: str
    from_location_id: str
    to_location_id: str
    from_name: str
    to_name: str
    direction_label: str
    base_is_blocked: bool
    effective_is_blocked: bool


class CampaignSaveWorldPreviewResponse(BaseModel):
    """Pre-flight preview for saving a running campaign's world to the library."""

    campaign_id: str
    source_world_id: str
    source_world_name: str
    suggested_copy_name: str
    can_update_existing: bool
    update_disabled_reason: CampaignSaveWorldDisabledReason | None = None
    current_world_timestamp: str
    base_starting_timestamp: str
    unlock_lore: bool
    counts: CampaignSaveWorldCounts
    delta: CampaignSaveWorldDelta
    future_history_excluded_counts: CampaignSaveWorldFutureHistoryCounts = Field(
        default_factory=CampaignSaveWorldFutureHistoryCounts
    )
    validation_errors: list[str] = Field(default_factory=list)
    update_impact: CampaignSaveWorldUpdateImpact | None = None
    bundled_cast_count: int = 0
    campaign_created_cast_count: int = 0
    branch_lock_override_count: int = 0
    branch_lock_changes: list[CampaignSaveWorldBranchLockChange] = Field(default_factory=list)


class CampaignSaveWorldRequest(BaseModel):
    """Request payload for materializing an active campaign's world into the library."""

    mode: CampaignSaveWorldMode = "save_as"
    name: str = Field(..., min_length=1, max_length=160)
    include_major_events: bool = False
    use_current_clock: bool = False
    allow_future_history: bool = False
    bake_branch_lock_overrides: bool = False
    include_campaign_created_cast: bool = True

    @field_validator("name")
    @classmethod
    def _validate_clean_name(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("World name must not be empty.")
        if len(cleaned) > 160:
            raise ValueError("World name must be at most 160 characters.")
        return cleaned


class CampaignSaveWorldResponse(BaseModel):
    """Result payload after saving or updating a library world from a campaign."""

    world: WorldRecord
    mode: CampaignSaveWorldMode
    major_events_included: int = 0
