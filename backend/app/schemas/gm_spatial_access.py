"""Leaf Pydantic v2 schemas for Neuromancer GM Talk spatial access & lock proposals."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.turn import CampaignStateBundle

GmSpatialAccessChangeKind = Literal[
    "world_unblocked",
    "world_relocked",
    "world_lock_reset",
    "actor_access_granted",
    "actor_access_revoked",
    "bind_item_key",
    "unbind_item_key",
]

GmSpatialAccessProposalStatus = Literal["pending", "confirmed", "cancelled"]


class GmSpatialAccessChangeItem(BaseModel):
    """Single editable lock, clearance, or key-binding operation inside a GM proposal."""

    id: str = Field(..., min_length=1, max_length=128)
    kind: GmSpatialAccessChangeKind
    from_location_id: str = Field(..., min_length=1, max_length=128)
    to_location_id: str = Field(..., min_length=1, max_length=128)
    from_location_name: str = Field(default="", max_length=160)
    to_location_name: str = Field(default="", max_length=160)
    bidirectional: bool = True
    actor_id: str | None = Field(default=None, max_length=128)
    actor_name: str | None = Field(default=None, max_length=160)
    item_id: str | None = Field(default=None, max_length=128)
    item_name: str | None = Field(default=None, max_length=160)
    include: bool = True


class GmSpatialAccessProposalDraft(BaseModel):
    """Staged spatial access proposal draft editable prior to GM Mode confirmation."""

    summary: str = Field(..., min_length=1, max_length=200)
    rationale: str = Field(default="", max_length=600)
    changes: list[GmSpatialAccessChangeItem] = Field(
        default_factory=list, max_length=12
    )
    source_turns: list[int] = Field(default_factory=list, max_length=12)

    @field_validator("summary", "rationale", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> str:
        return str(value or "").strip()


class GmSpatialAccessProposal(BaseModel):
    """Non-mutating spatial lock/access proposal card attached to a GM Talk reply."""

    id: str
    status: GmSpatialAccessProposalStatus = "pending"
    draft: GmSpatialAccessProposalDraft
    masked_secret: bool = False
    created_at: str = ""


class GmSpatialAccessProposalConfirmRequest(BaseModel):
    """Request payload for `POST /api/campaigns/{id}/gm/spatial-access-proposals/{proposal_id}/confirm`."""

    proposal_message_id: str | None = Field(default=None, max_length=128)
    draft: GmSpatialAccessProposalDraft | None = None


class GmSpatialAccessProposalConfirmResponse(BaseModel):
    """Confirmed spatial access update response carrying slimmed campaign bundle and proposal."""

    bundle: CampaignStateBundle
    proposal: GmSpatialAccessProposal
