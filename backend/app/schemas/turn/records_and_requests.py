"""Turn node records, campaign bundles, deltas, and turn submit payloads."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY
from app.schemas.chapter import CampaignChapterRecord
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.party import PartyActionSpec
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.pov import PovReplayMode, TurnPovViewRecord
from app.schemas.prose_diagnostics import (
    AppliedProseHintRecord,
    ProseVarietySummary,
)
from app.schemas.routing import TurnRoutingDecision
from app.schemas.telemetry import TurnTelemetry
from app.schemas.turn.post_turn_deltas import PostTurnStateDelta
from app.schemas.turn.post_turn_world import MajorEventRecord
from app.schemas.turn.slim_bundle import (
    CampaignTurnWindowMeta,
    TurnSpeakerDisplay,
    TurnTreeNodeSummary,
)
from app.schemas.turn.pre_turn import (
    CampaignWorldSettings,
    CharacterChoiceSet,
    CharacterWhisper,
    DiceMode,
    PreTurnAnalysis,
    RecalledMemoryItem,
    WorldStateSnapshot,
)
from app.schemas.turn.progress_and_episodes import EpisodicChunkRecord
from app.schemas.world import (
    LocationContainer,
    LocationEdge,
    LocationNode,
    LoreNode,
    NeighborLocationView,
    validate_container_hierarchy_integrity,
)


SYNTHETIC_WAYPOINT_ACTORS: frozenset[str] = frozenset(
    {"__arrival__", "__fast_travel__"}
)
NON_CHARACTER_ACTORS: frozenset[str] = frozenset(
    {"__narrator__", "__solo__", "__arrival__", "__fast_travel__"}
)


class TurnNodeRecord(BaseModel):
    """Single exchange node in the branching conversation tree."""

    id: str
    campaign_id: str
    parent_turn_id: str | None = None
    depth_index: int
    user_message: str
    actor_id: str
    pov_actor_id: str | None = Field(
        default=None,
        description="Character ID acting as the POV author on this turn (null on unbackfilled legacy turns).",
    )
    raw_prose: str
    original_raw_prose: str | None = None
    cognition: CognitionBlock
    cognitions: dict[str, CognitionBlock] = Field(
        default_factory=dict,
        description="Per-character Phase 3 CognitionBlocks keyed by character_id.",
    )
    cognition_character_names: dict[str, str] = Field(
        default_factory=dict,
        description="Display name lookup for characters in cognitions.",
    )
    pre_turn: PreTurnAnalysis
    post_turn: PostTurnStateDelta | None = None
    world_snapshot: WorldStateSnapshot
    character_state: CharacterStateSnapshot | None = None
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    is_slim: bool = False
    speaker_display: TurnSpeakerDisplay | None = None
    recalled_items_count: int | None = None
    whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Targeted whispers and directed perceptions associated with this turn.",
    )
    recalled_items: list[RecalledMemoryItem] = Field(default_factory=list)
    telemetry: TurnTelemetry | None = None
    routing: TurnRoutingDecision | None = None
    is_bookmarked: bool = False
    user_note: str | None = None
    created_at: str


class CampaignRecord(BaseModel):
    """A playable roleplay campaign linking a World, Character, and Turn Tree."""

    id: str
    name: str
    world_id: str
    character_id: str | None = None
    world_name: str | None = None
    character_name: str | None = None
    character_portrait_url: str | None = None
    persona_id: str | None = None
    persona_character_id: str | None = None
    active_pov_actor_id: str | None = None
    persona_snapshot: PersonaRecord | None = None
    participant_character_ids: list[str] = Field(default_factory=list)
    active_leaf_turn_id: str | None = None
    prompt_preset_id: str | None = None
    world_settings: CampaignWorldSettings = Field(default_factory=CampaignWorldSettings)
    pov_replay_mode: PovReplayMode = "replay"
    pov_cut_anchor_turn_id: str | None = None
    created_at: str


class ActiveBranchMajorEventRecord(BaseModel):
    """Compact active-branch Major Event reference preserved across closed chapters."""

    turn_id: str
    depth_index: int
    major_event: MajorEventRecord


class CampaignStateBundle(BaseModel):
    """Full or slim live state returned to the Frontend Studio & Inspector."""

    campaign: CampaignRecord
    bundle_mode: Literal["full", "slim"] = "full"
    active_branch_turns: list[TurnNodeRecord]
    all_turn_nodes: list[TurnNodeRecord]
    turn_tree: list[TurnTreeNodeSummary] = Field(default_factory=list)
    active_branch_major_events: list[ActiveBranchMajorEventRecord] = Field(
        default_factory=list
    )
    turn_window: CampaignTurnWindowMeta | None = None
    previous_turn_character_states: dict[str, CharacterStateSnapshot] = Field(
        default_factory=dict
    )
    current_world_snapshot: WorldStateSnapshot
    current_character_state: CharacterStateSnapshot | None = None
    current_persona_turn_state: PersonaTurnStateSnapshot | None = None
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    character_records: dict[str, CharacterRecord] = Field(default_factory=dict)
    present_character_ids: list[str] = Field(default_factory=list)
    containers: list[LocationContainer] = Field(default_factory=list)
    active_location: LocationNode
    neighbor_locations: list[NeighborLocationView]
    visible_locations: list[LocationNode]
    visible_edges: list[LocationEdge] = Field(default_factory=list)
    world_lore_nodes: list[LoreNode] = Field(default_factory=list)
    episodic_chunks: list[EpisodicChunkRecord]
    all_episodic_chunks: list[EpisodicChunkRecord] = Field(default_factory=list)
    chapters: list[CampaignChapterRecord] = Field(default_factory=list)
    pov_views_by_turn_id: dict[str, TurnPovViewRecord] = Field(default_factory=dict)
    prose_variety_summary: ProseVarietySummary | None = None


class ChapterTurnsResponse(BaseModel):
    """On-demand turns slice for a single closed chapter."""

    chapter_id: str
    turns: list[TurnNodeRecord] = Field(default_factory=list)
    pov_views_by_turn_id: dict[str, TurnPovViewRecord] = Field(default_factory=dict)


class UnchapteredTurnsWindowResponse(BaseModel):
    """On-demand earlier unchaptered turns batch and updated window metadata."""

    turns: list[TurnNodeRecord] = Field(default_factory=list)
    turn_window: CampaignTurnWindowMeta
    pov_views_by_turn_id: dict[str, TurnPovViewRecord] = Field(default_factory=dict)


class TurnInspectionDetailResponse(BaseModel):
    """Full turn and parent snapshot payload for on-demand inspection modals."""

    turn: TurnNodeRecord
    parent_world_snapshot: WorldStateSnapshot | None = None
    parent_character_states: dict[str, CharacterStateSnapshot] = Field(
        default_factory=dict
    )
    parent_character_state: CharacterStateSnapshot | None = None


class CampaignTurnDelta(BaseModel):
    """Slim incremental post-turn delta emitted by phase5_complete (omits O(N) turn arrays)."""

    campaign: CampaignRecord
    turn: TurnNodeRecord
    current_world_snapshot: WorldStateSnapshot
    current_character_state: CharacterStateSnapshot | None = None
    current_persona_turn_state: PersonaTurnStateSnapshot | None = None
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    character_records: dict[str, CharacterRecord] = Field(default_factory=dict)
    present_character_ids: list[str] = Field(default_factory=list)
    containers: list[LocationContainer] = Field(default_factory=list)
    active_location: LocationNode
    neighbor_locations: list[NeighborLocationView]
    visible_locations: list[LocationNode]
    visible_edges: list[LocationEdge] = Field(default_factory=list)
    world_lore_nodes: list[LoreNode] = Field(default_factory=list)
    episodic_chunks: list[EpisodicChunkRecord]
    all_episodic_chunks: list[EpisodicChunkRecord] = Field(default_factory=list)
    chapters: list[CampaignChapterRecord] = Field(default_factory=list)
    pov_views_by_turn_id: dict[str, TurnPovViewRecord] = Field(default_factory=dict)
    prose_variety_summary: ProseVarietySummary | None = None


class CampaignMapUpdatePayload(BaseModel):
    """Atomic turn-anchored spatial map update payload during an active campaign."""

    containers: list[LocationContainer] = Field(default_factory=list)
    locations: list[LocationNode] = Field(default_factory=list)
    edges: list[LocationEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_map(self) -> CampaignMapUpdatePayload:
        validate_container_hierarchy_integrity(
            world_id=None,
            containers=self.containers,
            locations=self.locations,
        )
        return self


class CampaignCharacterMemoriesUpdateRequest(BaseModel):
    """Payload to update campaign-scoped memory shards for a character."""

    memory_shards: list[MemoryShard] = Field(default_factory=list)


class TurnSubmitRequest(BaseModel):
    """Payload to execute a 4-phase roleplay turn (or swipe/branch from parent_turn_id)."""

    user_message: str = Field(default="")
    whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Targeted whispers and directed perceptions associated with this turn.",
    )
    parent_turn_id: str | None = Field(
        default=None,
        description=(
            "Parent turn ID to branch from. If omitted, uses campaign's active_leaf_turn_id. "
            "Pass an earlier turn ID to regenerate (swipe) or branch the timeline."
        ),
    )
    dice_mode: DiceMode = Field(
        default="auto",
        description="RNG mechanics mode: 'auto' (LLM decides if roll needed), 'forced' (guarantees a roll), 'disabled' (roll never performed).",
    )
    manual_dice_override: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Optional manual d20 roll value (1-20), valid only when dice_mode is 'forced'.",
    )
    override_location_id: str | None = Field(
        default=None,
        description="Optional location ID override to force the scene location for this turn or swipe.",
    )
    narrative_mode: Literal[
        "standard",
        "describe",
        "advance",
        "complication",
        "custom",
    ] = Field(
        default="standard",
        description="Turn execution mode: 'standard' for NPC dialogue/actions, or narrator modes for objective world descriptions.",
    )
    narrator_directive: str | None = Field(
        default=None,
        description="Optional guidance for the narrator meta-actor (e.g. specific environmental focus, duration, or event).",
    )
    duration_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_TURN_ELAPSED_MINUTES_SANITY,
        description="Optional explicit minutes to advance the in-game clock when narrative_mode is 'advance'.",
    )
    target_world_timestamp: str | None = Field(
        default=None,
        max_length=32,
        description="Optional explicit target canonical timestamp ('YYYY-MM-DD HH:MM') when narrative_mode is 'advance'.",
    )
    character_choices: dict[str, CharacterChoiceSet] = Field(
        default_factory=dict,
        description="Optional director choices keyed by character_id to guide Phase 3 planning.",
    )
    party_action: PartyActionSpec | None = Field(
        default=None,
        description="Explicit party management action (/party slash command or Party Modal control).",
    )
    search_action: bool = Field(
        default=False,
        description="True when submitting a /search room inspection turn (forces DC 12 Perception/Investigation roll).",
    )
    search_focus: str | None = Field(
        default=None,
        max_length=240,
        description="Optional focus target supplied to /search (e.g., 'behind the counter').",
    )
    route_override_rule_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional explicit route override ('primary' or an enabled routing rule ID).",
    )
    release_sticky_route: bool = Field(
        default=False,
        description="When True, clears any inherited sticky routing cooldown before evaluating this turn.",
    )
    prose_guidance: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional single-turn ephemeral guidance for Phase 4 prose generation.",
    )
    applied_prose_hints: list[AppliedProseHintRecord] = Field(
        default_factory=list,
        max_length=12,
        description="Optional structured attribution metadata for diagnostic hints active on this turn.",
    )
    fast_travel_edge_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional directed edge ID requesting zero-LLM fast-track exit travel when eligible.",
    )
    fast_travel_target_location_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional visited destination location ID requesting multi-hop zero-LLM fast-track travel when eligible.",
    )
    threshold_target_location_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional adjacent blocked location ID explicitly targeted by /knock or exit quick-action.",
    )

    @field_validator("prose_guidance", mode="before")
    @classmethod
    def _normalize_prose_guidance(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = str(v).strip()
        return cleaned or None

    @field_validator("narrative_mode", mode="before")
    @classmethod
    def _coerce_legacy_narrative_mode(cls, v: Any) -> Any:
        if v == "perception":
            return "custom"
        return v

    @field_validator("user_message", mode="before")
    @classmethod
    def _coerce_user_message(cls, v: Any) -> str:
        if v is None:
            return ""
        return str(v)

    @model_validator(mode="after")
    def _reconcile_dice_mode_and_override(self) -> TurnSubmitRequest:
        if "dice_mode" not in self.model_fields_set and self.manual_dice_override is not None:
            self.dice_mode = "forced"
        if self.dice_mode != "forced":
            self.manual_dice_override = None
        if self.dice_mode == "disabled" and any(
            cs.has_gates for cs in self.character_choices.values()
        ):
            self.dice_mode = "auto"
        return self
