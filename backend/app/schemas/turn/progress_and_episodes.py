"""Turn pipeline SSE progress events and episodic chunk schemas."""

from __future__ import annotations

from typing import Literal
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, Field, model_validator

from app.schemas.character import CognitionBlock
from app.schemas.turn.post_turn_deltas import CharacterAgentDelta
from app.schemas.turn.post_turn_world import WorldPostTurnDelta
from app.schemas.turn.pre_turn import ChoiceComplianceOutcome


CharacterSpotlightRole = Literal[
    "primary_speaker",
    "co_present",
    "remote_comms",
    "threshold",
]


class Phase3RosterEntry(BaseModel):
    """Single character entry in the Phase 3 Multi-Cognition execution roster."""

    character_id: str
    character_name: str
    role: CharacterSpotlightRole


class Phase3ProgressEvent(BaseModel):
    """Real-time lifecycle event emitted over SSE during Phase 3 Multi-Cognition."""

    event: Literal[
        "phase3_start",
        "phase3_agent_start",
        "phase3_agent_complete",
        "phase3_agent_error",
        "phase3_complete",
    ]
    dispatch_mode: str | None = None
    roster: list[Phase3RosterEntry] | None = None
    character_id: str | None = None
    character_name: str | None = None
    role: CharacterSpotlightRole | None = None
    cognition: CognitionBlock | None = None
    cognitions: dict[str, CognitionBlock] | None = None
    character_names: dict[str, str] | None = None
    used_fallback: bool = False
    choice_compliance: ChoiceComplianceOutcome | None = None
    choice_compliance_note: str | None = None
    error: str | None = None


Phase3ProgressCallback = Callable[[Phase3ProgressEvent], Awaitable[None]]


Phase5AgentKind = Literal["world_clerk", "character"]


Phase4AgentKind = Phase5AgentKind


class Phase5RosterEntry(BaseModel):
    agent_key: str  # "clerk" for Global World Clerk, or character.id
    kind: Phase5AgentKind
    label: str      # "clerk" or character.name
    channel: Literal["local", "remote_comms", "threshold"] = "local"


Phase4RosterEntry = Phase5RosterEntry


class Phase5ProgressEvent(BaseModel):
    event: Literal[
        "phase5_start",
        "phase5_agent_start",
        "phase5_agent_complete",
        "phase5_agent_error",
        "phase5_arbitration_start",
        "phase4_start",
        "phase4_agent_start",
        "phase4_agent_complete",
        "phase4_agent_error",
        "phase4_arbitration_start",
    ]
    turn_id: str
    dispatch_mode: str | None = None
    roster: list[Phase5RosterEntry] | None = None
    agent_key: str | None = None
    kind: Phase5AgentKind | None = None
    label: str | None = None
    channel: Literal["local", "remote_comms", "threshold"] = "local"
    world_delta: WorldPostTurnDelta | None = None
    character_delta: CharacterAgentDelta | None = None
    contested_agent_keys: list[str] | None = None
    error: str | None = None


Phase4ProgressEvent = Phase5ProgressEvent


Phase5ProgressCallback = Callable[[Phase5ProgressEvent], Awaitable[None]]


Phase4ProgressCallback = Phase5ProgressCallback


class EpisodicChunkLLMOutput(BaseModel):
    """Structured LLM output for Phase 5 episodic compaction."""

    title: str = Field(
        default="",
        description="Short 3-6 word evocative title for the episode.",
    )
    synopsis_text: str = Field(
        default="",
        description="Strictly 1 compact sentence (15-25 words) capturing the core outcome of the episode for LOD synopsis.",
    )
    summary_text: str = Field(
        default="",
        description="Cohesive 2-4 sentence episodic summary paragraph focusing on objective storyline progression.",
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="3-6 concrete entity or event keywords from this episode for lexical retrieval.",
    )

    @model_validator(mode="after")
    def _sanitize_fields(self) -> EpisodicChunkLLMOutput:
        self.title = " ".join(self.title.replace("\r", " ").replace("\n", " ").split()).strip()[:120]
        self.synopsis_text = " ".join(self.synopsis_text.replace("\r", " ").replace("\n", " ").split()).strip()
        self.summary_text = " ".join(self.summary_text.replace("\r", " ").replace("\n", " ").split()).strip()
        cleaned_kw: list[str] = []
        seen_kw: set[str] = set()
        for kw in self.keywords:
            if not isinstance(kw, str):
                continue
            c = " ".join(kw.replace("\r", " ").replace("\n", " ").split()).strip()
            if c and c.lower() not in seen_kw:
                seen_kw.add(c.lower())
                cleaned_kw.append(c)
        self.keywords = cleaned_kw[:8]
        return self


class EpisodicChunkRecord(BaseModel):
    """Compressed episodic summary for Zone 2 & semantic vector retrieval."""

    id: str
    campaign_id: str
    start_turn_depth: int
    end_turn_depth: int
    leaf_turn_id: str
    title: str = ""
    synopsis_text: str = ""
    summary_text: str
    keywords: list[str] = Field(default_factory=list)
    witness_character_ids: list[str] = Field(default_factory=list)
    salience_score: int = Field(default=5, ge=1, le=10)
    created_at: str
