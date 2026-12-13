"""Top-level world records, commit payloads, and campaign lore/prop update DTOs."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.seed import SeedUpdateInfo
from app.schemas.world.drafts import (
    LocationContainerDraft,
    LocationLoreNodeDraft,
    LocationNodeCommitDraft,
    WorldWizardDraft,
)
from app.schemas.world.entities import (
    LocationContainer,
    LocationEdge,
    LocationNode,
    LocationProp,
    LoreNode,
    WorldGlobalRules,
    WorldMediaItem,
)
from app.schemas.world.validation_and_unsupported import (
    _enforce_world_level_lore_nodes,
    validate_container_hierarchy_integrity,
    validate_world_reachability,
)


class WorldWizardCommitPayload(WorldWizardDraft):
    """Strict World Wizard commit payload supporting user-authored containers, portals, and layout."""

    locations: list[LocationNodeCommitDraft]  # type: ignore[assignment]
    containers: list[LocationContainerDraft] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_containers(self) -> WorldWizardCommitPayload:
        validate_container_hierarchy_integrity(
            world_id=None,
            containers=self.containers,
            locations=self.locations,
        )
        return self


class WorldRecord(BaseModel):
    """Complete persisted world with spatial topology and lore."""

    id: str
    name: str
    global_rules: WorldGlobalRules
    pending_deletion: bool = False
    created_at: str
    containers: list[LocationContainer] = Field(default_factory=list)
    locations: list[LocationNode] = Field(default_factory=list)
    edges: list[LocationEdge] = Field(default_factory=list)
    lore_nodes: list[LoreNode] = Field(default_factory=list)
    media: list[WorldMediaItem] = Field(default_factory=list)
    bundled_cast_count: int = Field(
        default=0,
        ge=0,
        description="Count of non-deleted world-bundled secondary characters belonging to this world.",
    )
    unsupported_fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Read-only deprecated or unrecognized future .zcc attributes excluded from LLM prompts.",
    )
    seed_update: SeedUpdateInfo | None = Field(
        default=None,
        description="Library-only showcase seed update availability metadata (excluded from .zcc exports and campaigns).",
    )

    @field_validator("lore_nodes")
    @classmethod
    def _validate_world_lore(cls, v: list[LoreNode]) -> list[LoreNode]:
        return _enforce_world_level_lore_nodes(v)

    @model_validator(mode="after")
    def _validate_containers(self) -> WorldRecord:
        validate_container_hierarchy_integrity(
            world_id=self.id,
            containers=self.containers,
            locations=self.locations,
        )
        return self


class WorldSeedUpdateResponse(BaseModel):
    """Response payload after updating a seeded world (optionally preserving a custom copy)."""

    updated_world: WorldRecord
    preserved_copy: WorldRecord | None = None


class WorldUpdatePayload(BaseModel):
    """Payload for updating a world (in-place if unused, or silently forked if used by a campaign)."""

    name: str
    global_rules: WorldGlobalRules
    containers: list[LocationContainer] = Field(default_factory=list)
    locations: list[LocationNode] = Field(default_factory=list)
    edges: list[LocationEdge] = Field(default_factory=list)
    lore_nodes: list[LoreNode] = Field(default_factory=list)
    unsupported_fields: dict[str, Any] | None = None

    @field_validator("lore_nodes")
    @classmethod
    def _validate_world_lore(cls, v: list[LoreNode]) -> list[LoreNode]:
        return _enforce_world_level_lore_nodes(v)

    @model_validator(mode="after")
    def _validate_containers(self) -> WorldUpdatePayload:
        validate_container_hierarchy_integrity(
            world_id=None,
            containers=self.containers,
            locations=self.locations,
        )
        validate_world_reachability(
            locations=self.locations,
            edges=self.edges,
        )
        return self


class CampaignLocationLoreUpdatePayload(BaseModel):
    """Atomic Copy-on-Write location lore replacement payload during an active campaign."""

    lore_nodes: list[LocationLoreNodeDraft] = Field(default_factory=list)


class CampaignContainerLoreUpdatePayload(BaseModel):
    """Atomic Copy-on-Write Level 1 container lore replacement payload during an active campaign."""

    lore_nodes: list[LocationLoreNodeDraft] = Field(default_factory=list)


class CampaignLocationPropsUpdatePayload(BaseModel):
    """Atomic Copy-on-Write Level 0 location props replacement payload during an active campaign (GM Mode)."""

    props: list[LocationProp] = Field(default_factory=list)
