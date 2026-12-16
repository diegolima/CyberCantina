"""Leaf schemas for live viewpoint switching, handover synthesis cache, and autonomy stance."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.character.items_and_markup import sanitize_character_markup

AutonomyStance = Literal["autonomous", "cautious"]
PovReplayMode = Literal["cut", "replay"]


class PovHandoverBondDraft(BaseModel):
    """Editable relational bond snapshot carried over when handing a POV actor to AI control."""

    target_actor_id: str
    target_name: str = ""
    warmth: float = Field(default=0.0, ge=-1.0, le=1.0)
    trust: float = Field(default=0.0, ge=-1.0, le=1.0)
    respect: float = Field(default=0.0, ge=-1.0, le=1.0)
    grievance: float = Field(default=0.0, ge=0.0, le=1.0)
    obligation: float = Field(default=0.0, ge=-1.0, le=1.0)
    relationship_note: str = Field(default="", max_length=240)

    @model_validator(mode="after")
    def _sanitize_text(self) -> PovHandoverBondDraft:
        self.target_actor_id = str(self.target_actor_id or "").strip()
        self.target_name = sanitize_character_markup(self.target_name or "", single_line=True)
        self.relationship_note = sanitize_character_markup(
            self.relationship_note or "", single_line=True
        )[:240]
        return self


class PovHandoverDraft(BaseModel):
    """Editable CARE mood, bonds, goals, and autonomy stance seeded on POV handover."""

    mood_label: str = Field(default="Composed", max_length=120)
    valence: float = Field(default=0.0, ge=-1.0, le=1.0)
    arousal: float = Field(default=0.4, ge=0.0, le=1.0)
    active_want: str = Field(default="", max_length=500)
    active_plan: str = Field(default="", max_length=500)
    bonds: list[PovHandoverBondDraft] = Field(default_factory=list)
    autonomy_stance: AutonomyStance = "autonomous"

    @model_validator(mode="after")
    def _sanitize_fields(self) -> PovHandoverDraft:
        self.mood_label = (
            sanitize_character_markup(self.mood_label or "", single_line=True)[:120]
            or "Composed"
        )
        self.active_want = sanitize_character_markup(self.active_want or "")[:500]
        self.active_plan = sanitize_character_markup(self.active_plan or "")[:500]
        deduped: list[PovHandoverBondDraft] = []
        seen: set[str] = set()
        for bond in self.bonds:
            if not bond.target_actor_id or bond.target_actor_id in seen:
                continue
            seen.add(bond.target_actor_id)
            deduped.append(bond)
        self.bonds = deduped
        return self


class PovHandoverCacheEntry(BaseModel):
    """Target-independent cached handover synthesis keyed by (campaign_id, turn_id, outgoing_actor_id)."""

    campaign_id: str
    turn_id: str
    outgoing_actor_id: str
    draft: PovHandoverDraft
    source_hash: str
    model_name: str = ""
    created_at: str
