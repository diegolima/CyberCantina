"""Leaf Pydantic v2 schemas for GM Talk ('Neuromancer') out-of-character chat."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.affective import coerce_temperament_archetype
from app.schemas.chapter import CampaignChapterRecord
from app.schemas.character import (
    CharacterJoinEntryMode,
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
    coerce_item_list,
    normalize_address_aliases,
    sanitize_character_markup,
)
from app.schemas.gm_spatial_access import (  # noqa: F401
    GmSpatialAccessChangeItem,
    GmSpatialAccessChangeKind,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalConfirmRequest,
    GmSpatialAccessProposalConfirmResponse,
    GmSpatialAccessProposalDraft,
    GmSpatialAccessProposalStatus,
)
from app.schemas.party import (
    AppointmentEntry,
    DEFAULT_DWELL_MINUTES,
    MAX_DWELL_MINUTES,
    MAX_UNIT_SPEED_MODIFIER,
    MIN_UNIT_SPEED_MODIFIER,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import (
    MAX_LORE_EVENT_TIMESTAMP_LENGTH,
    WorldLoreCategory,
    WorldLoreNodeDraft,
    normalize_and_validate_entity_tags,
    normalize_lore_category,
    normalize_lore_event_timestamp,
)

GmModelRole = Literal["primary", "clerk"]
GmModelOverride = Literal["default", "chapter"]
GmMentionKind = Literal["character", "persona", "lore", "location", "container", "turn", "chapter", "mechanic"]
GmMentionCategory = Literal["characters", "lore", "locations", "containers", "turns", "chapters", "mechanics"]
GmCodexProposalStatus = Literal["pending", "confirmed", "cancelled"]
GmMovementPlanAction = Literal["set", "clear", "clear_route", "clear_routine", "clear_appointments"]
GmChapterChangeField = Literal["title", "summary", "prose_hunk", "novel_prose_replace"]

_CODEX_REASONING_TAGS = ("think", "thought", "reasoning", "scratchpad")


def _strip_reasoning_blocks_linear(text: str) -> str:
    """Linearly strip `<think>`, `<thought>`, `<reasoning>`, and `<scratchpad>` blocks without ReDoS."""
    if not text:
        return ""
    out: list[str] = []
    lower = text.lower()
    idx = 0
    n = len(text)
    while idx < n:
        lt = lower.find("<", idx)
        if lt == -1:
            out.append(text[idx:])
            break
        matched_tag: str | None = None
        tag_end = -1
        for tag in _CODEX_REASONING_TAGS:
            prefix = f"<{tag}"
            if lower.startswith(prefix, lt):
                after = lt + len(prefix)
                if after < n and lower[after] in (">", " ", "\t", "\n", "\r"):
                    close_gt = lower.find(">", after)
                    if close_gt != -1:
                        matched_tag = tag
                        tag_end = close_gt + 1
                        break
        if matched_tag is None:
            out.append(text[idx : lt + 1])
            idx = lt + 1
            continue
        out.append(text[idx:lt])
        close_token = f"</{matched_tag}>"
        close_pos = lower.find(close_token, tag_end)
        if close_pos == -1:
            break
        idx = close_pos + len(close_token)
    return "".join(out).strip()


def _normalize_inline_emphasis_tags(text: str) -> str:
    """Convert strict `<i>`/`<em>` tags to Markdown `*` without touching `<` comparisons."""
    out = text
    for token in ("<i>", "</i>", "<I>", "</I>", "<em>", "</em>", "<EM>", "</EM>"):
        out = out.replace(token, "*")
    return out


def sanitize_codex_draft_text(text: Any, *, strip_ooc_sources: bool = True) -> str:
    """Strip reasoning wrappers, inline emphasis HTML tags, and trailing OOC turn citations."""
    if not isinstance(text, str):
        return ""
    cleaned = _normalize_inline_emphasis_tags(_strip_reasoning_blocks_linear(text))
    if not strip_ooc_sources:
        return cleaned.strip()

    lines = [ln.rstrip() for ln in cleaned.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()

    while lines:
        tail = lines[-1].strip()
        tail_unwrapped = tail.strip("*_ `").lower()
        is_ooc_source = (
            tail_unwrapped.startswith("sources:")
            or tail_unwrapped.startswith("source:")
            or tail_unwrapped.startswith("grounded in turn")
            or tail_unwrapped.startswith("first observed in turn")
        )
        if is_ooc_source and ("turn" in tail_unwrapped or "episode" in tail_unwrapped):
            lines.pop()
            while lines and not lines[-1].strip():
                lines.pop()
            continue
        break

    return "\n".join(lines).strip()


class GmMentionRef(BaseModel):
    """Structured reference pinned by a player via `@` mention in GM Talk."""

    kind: GmMentionKind
    id: str = Field(..., min_length=1, max_length=256)
    label: str = Field(..., min_length=1, max_length=200)


class GmMentionCandidate(BaseModel):
    """Live-search candidate returned by `GET /api/campaigns/{id}/gm/mentions`."""

    kind: GmMentionKind
    category: GmMentionCategory
    id: str
    label: str
    subtitle: str = ""
    badge: str = ""


class GmSourceRef(BaseModel):
    """Source attribution entry shown under a GM Talk assistant reply."""

    kind: str
    id: str
    label: str


class GmCodexDuplicateMatch(BaseModel):
    """Existing World Codex entry sharing a title or keyword overlap with a draft."""

    id: str
    title: str
    category: WorldLoreCategory
    is_base_world: bool = False
    match_reason: str = ""


class GmWorldLoreDraftLLMOutput(BaseModel):
    """Grammar-constrained LLM output for drafting a campaign-scoped World Codex entry."""

    category: WorldLoreCategory = Field(
        ...,
        description="World Codex category: history, culture, faction, figure, rumor, threat, or artifact.",
    )
    title: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Concise in-universe Codex title without OOC turn citations or subtitles.",
    )
    entity_tags: list[str] = Field(
        ...,
        min_length=1,
        max_length=20,
        description="3 to 8 concise trigger keywords or entity names for Codex search and RAG recall.",
    )
    content: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Concise in-universe encyclopedia description grounded in observed campaign facts; exclude OOC turn citations.",
    )
    event_timestamp: str | None = Field(
        default=None,
        max_length=MAX_LORE_EVENT_TIMESTAMP_LENGTH,
        description="Optional in-world date/timestamp when `category == 'history'` (None for other categories).",
    )
    is_major_event: bool = Field(
        default=False,
        description="True when a `history` entry marks an irreversible world milestone.",
    )
    source_turns: list[int] = Field(
        default_factory=list,
        description="Optional branch turn numbers supporting this entry (UI provenance metadata only; not stored in content).",
    )

    @model_validator(mode="before")
    @classmethod
    def _sanitize_codex_draft(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        raw_title = sanitize_codex_draft_text(out.get("title"), strip_ooc_sources=True)
        # Keep title single-line and bounded
        title_line = " ".join(raw_title.split())[:120].strip()
        out["title"] = title_line or "Untitled Codex Entry"

        raw_content = sanitize_codex_draft_text(out.get("content"), strip_ooc_sources=True)
        if len(raw_content) > 2000:
            raw_content = raw_content[:1997].rstrip() + "..."
        out["content"] = raw_content

        out["category"] = normalize_lore_category(
            out.get("category"),
            allow_secret=False,
            allow_artifact=True,
            strict=False,
        )

        raw_tags = out.get("entity_tags")
        if isinstance(raw_tags, str):
            raw_tags = [part.strip() for part in raw_tags.replace("\n", ",").split(",") if part.strip()]
        out["entity_tags"] = normalize_and_validate_entity_tags(
            raw_tags,
            strict=False,
            fallback_title=out["title"],
            fallback_content=out["content"],
        )

        raw_turns = out.get("source_turns")
        turns: list[int] = []
        if isinstance(raw_turns, list):
            seen_turns: set[int] = set()
            for item in raw_turns:
                try:
                    tnum = int(item)
                except (TypeError, ValueError):
                    continue
                if tnum > 0 and tnum not in seen_turns:
                    seen_turns.add(tnum)
                    turns.append(tnum)
        out["source_turns"] = sorted(turns)
        if out["category"] != "history":
            out["event_timestamp"] = None
            out["is_major_event"] = False
        else:
            ev_ts = normalize_lore_event_timestamp(out.get("event_timestamp"), strict=False)
            out["event_timestamp"] = ev_ts
            out["is_major_event"] = bool(out.get("is_major_event", False))
        return out


class GmCodexProposal(BaseModel):
    """Tentative World Codex entry attached to a GM Talk reply awaiting deterministic confirmation."""

    id: str
    status: GmCodexProposalStatus = "pending"
    draft: WorldLoreNodeDraft
    source_turns: list[int] = Field(default_factory=list)
    duplicate_matches: list[GmCodexDuplicateMatch] = Field(default_factory=list)
    replace_lore_id: str | None = None
    saved_lore_id: str | None = None
    created_at: str = ""


class GmCodexDraftRequest(BaseModel):
    """Request payload for `POST /api/campaigns/{id}/gm/codex-draft`."""

    message_id: str | None = Field(default=None, max_length=128)
    instruction: str | None = Field(default=None, max_length=1000)


class GmCodexDraftResponse(BaseModel):
    """Response payload for `POST /api/campaigns/{id}/gm/codex-draft`."""

    message_id: str
    proposal: GmCodexProposal


class GmProposalActionRequest(BaseModel):
    """Request payload for updating a pending GM Codex or movement proposal state (cancellation)."""

    status: Literal["cancelled"]


class GmMovementPlanProposalDraft(BaseModel):
    """Constrained movement/routine plan draft proposed by Neuromancer for user confirmation."""

    unit_kind: Literal["party", "character"]
    unit_id: str = Field(..., min_length=1, max_length=128)
    unit_name: str = Field(..., min_length=1, max_length=200)
    action: GmMovementPlanAction = "set"
    mode: MovementPlanMode = "routine"
    target_location_ids: list[str] = Field(default_factory=list, max_length=16)
    route_stops: list[RouteStop] = Field(default_factory=list, max_length=16)
    routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=24)
    appointments: list[AppointmentEntry] = Field(default_factory=list, max_length=24)
    loop: bool = False
    dwell_minutes: int = Field(default=DEFAULT_DWELL_MINUTES, ge=0, le=MAX_DWELL_MINUTES)
    unit_speed_modifier: float = Field(
        default=1.0,
        ge=MIN_UNIT_SPEED_MODIFIER,
        le=MAX_UNIT_SPEED_MODIFIER,
    )
    depart_next_turn: bool = False
    mirror_to_attendees: bool = True
    rationale: str = Field(default="", max_length=400)

    def normalized_for_confirmation(self) -> tuple[GmMovementPlanProposalDraft, dict[str, Any]]:
        """Normalize a draft on confirmation and return `(normalized_draft, repo_update_kwargs)`."""
        clear_flag = self.action == "clear"
        clear_route_flag = self.action == "clear_route"
        clear_routine_flag = self.action == "clear_routine"
        clear_appointments_flag = self.action == "clear_appointments"
        partial_clear = clear_route_flag or clear_routine_flag or clear_appointments_flag
        if clear_flag:
            norm = self.model_copy(
                update={
                    "target_location_ids": [],
                    "route_stops": [],
                    "routine_entries": [],
                    "appointments": [],
                    "loop": False,
                    "depart_next_turn": False,
                }
            )
        elif clear_route_flag:
            norm = self.model_copy(
                update={
                    "target_location_ids": [],
                    "route_stops": [],
                    "loop": False,
                    "depart_next_turn": False,
                }
            )
        elif clear_routine_flag:
            norm = self.model_copy(update={"routine_entries": [], "depart_next_turn": False})
        elif clear_appointments_flag:
            norm = self.model_copy(update={"appointments": [], "depart_next_turn": False})
        else:
            hydrated_stops = list(self.route_stops) or [
                RouteStop(location_id=tid, linger_minutes=self.dwell_minutes)
                for tid in self.target_location_ids
            ]
            norm = self.model_copy(
                update={
                    "route_stops": hydrated_stops,
                    "target_location_ids": [s.location_id for s in hydrated_stops],
                    "mode": "manual" if hydrated_stops else "routine",
                    "depart_next_turn": bool(self.depart_next_turn and hydrated_stops),
                }
            )
        repo_kwargs: dict[str, Any] = {
            "clear": clear_flag,
            "clear_route": clear_route_flag,
            "clear_routine": clear_routine_flag,
            "clear_appointments": clear_appointments_flag,
            "mode": norm.mode,
            "target_location_ids": None,
            "route_stops": list(norm.route_stops) if norm.route_stops else None,
            "routine_entries": list(norm.routine_entries) if norm.routine_entries else None,
            "appointments": list(norm.appointments) if norm.appointments else None,
            "loop": (False if clear_route_flag else None) if partial_clear else norm.loop,
            "dwell_minutes": None if partial_clear else norm.dwell_minutes,
            "unit_speed_modifier": None if partial_clear else norm.unit_speed_modifier,
            "known_secret_links": None if partial_clear else [],
            "bypass_blocked_links": None if partial_clear else [],
            "depart_next_turn": (
                False if (clear_flag or clear_route_flag) else (None if partial_clear else norm.depart_next_turn)
            ),
            "mirror_to_attendees": self.mirror_to_attendees,
        }
        return norm, repo_kwargs


class GmMovementProposal(BaseModel):
    """Tentative Mode 1/Mode 2 movement or routine proposal attached to a GM Talk reply."""

    id: str
    status: GmCodexProposalStatus = "pending"
    draft: GmMovementPlanProposalDraft
    has_hidden_secret_stops: bool = False
    validation_warning: str | None = None
    created_at: str = ""


class GmMovementProposalConfirmRequest(BaseModel):
    """Request payload for `POST /api/campaigns/{id}/gm/movement-proposals/{proposal_id}/confirm`."""

    proposal_message_id: str | None = Field(default=None, max_length=128)
    draft: GmMovementPlanProposalDraft | None = None


class GmChapterProseEditInput(BaseModel):
    """Targeted search-and-replace hunk proposed for chapter novel prose."""

    old_text: str = Field(..., min_length=1)
    new_text: str = ""
    rationale: str = Field(default="", max_length=300)


class GmChapterChangeItem(BaseModel):
    """Single selectable and inline-editable item inside a chapter update proposal."""

    change_id: str
    field: GmChapterChangeField
    label: str
    before_text: str = ""
    after_text: str = ""
    context_before: str = ""
    context_after: str = ""
    rationale: str = ""
    applied: bool = False


class GmChapterProposal(BaseModel):
    """Non-mutating chapter update diff card staged by Campaign Neuromancer."""

    id: str
    status: GmCodexProposalStatus = "pending"
    chapter_id: str
    chapter_number: int = 1
    chapter_title: str = ""
    start_turn_depth: int = 0
    end_turn_depth: int = 0
    snapshot_hash: str
    rationale: str = ""
    changes: list[GmChapterChangeItem] = Field(default_factory=list)
    created_at: str = ""


class GmChapterProposalConfirmRequest(BaseModel):
    """Request payload for `POST /api/campaigns/{id}/gm/chapter-proposals/{proposal_id}/confirm`."""

    proposal_message_id: str | None = Field(default=None, max_length=128)
    selected_change_ids: list[str] = Field(default_factory=list, min_length=1, max_length=20)
    edited_values: dict[str, str] = Field(default_factory=dict)


class GmChapterProposalConfirmResponse(BaseModel):
    """Confirmed chapter update response carrying slimmed bundle plus full updated chapter."""

    bundle: CampaignStateBundle
    proposal: GmChapterProposal
    chapter: CampaignChapterRecord


class GmCharacterProposalDraft(BaseModel):
    """Editable campaign NPC creation draft staged by Campaign Neuromancer."""

    name: str = Field(..., min_length=1, max_length=120)
    tagline: str = Field(..., min_length=1, max_length=240)
    address_aliases: list[str] = Field(default_factory=list, max_length=20)
    species: str = Field(default="Human", max_length=80)
    pronouns: str = Field(default="", max_length=40)
    sex: str = Field(default="", max_length=40)
    age: str = Field(default="", max_length=40)
    core_persona: str = Field(..., min_length=1, max_length=2000)
    voice_anchors: list[VoiceAnchor] = Field(default_factory=list, max_length=3)
    temperament_archetype: str = Field(default="balanced")
    distinctive_features: list[str] = Field(default_factory=list, max_length=6)
    personality_traits: list[str] = Field(default_factory=list, max_length=6)
    communication_style: list[str] = Field(default_factory=list, max_length=6)
    equipped: list[ItemInstance] = Field(default_factory=list, max_length=6)
    memory_shards: list[MemoryShard] = Field(default_factory=list, max_length=4)
    location_id: str = Field(default="")
    location_name: str = Field(default="", max_length=200)
    entry_mode: CharacterJoinEntryMode = "arrived"
    suppress_arrival_cue: bool = False
    arc_objective_summary: str | None = Field(default=None, max_length=240)
    arc_objective_deadline: str | None = Field(default=None, max_length=80)
    active_want: str | None = Field(default=None, max_length=400)
    active_plan: str | None = Field(default=None, max_length=800)
    source_turns: list[int] = Field(default_factory=list, max_length=20)
    rationale: str = Field(default="", max_length=600)

    @field_validator("address_aliases", mode="before")
    @classmethod
    def _clean_aliases(cls, val: Any) -> list[str]:
        return normalize_address_aliases(val if isinstance(val, (list, tuple)) else [])

    @field_validator("equipped", mode="before")
    @classmethod
    def _coerce_equipped(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, strict_artifact_link=False)[:6]

    @field_validator("temperament_archetype", mode="before")
    @classmethod
    def _clean_temperament(cls, val: Any) -> str:
        return coerce_temperament_archetype(val)

    @model_validator(mode="after")
    def _sanitize_text(self) -> GmCharacterProposalDraft:
        self.name = sanitize_character_markup(self.name, single_line=True)[:120].strip()
        self.tagline = sanitize_character_markup(self.tagline, single_line=True)[:240].strip()
        self.core_persona = sanitize_character_markup(self.core_persona)[:2000].strip()
        self.location_name = sanitize_character_markup(self.location_name, single_line=True)[:200].strip()
        self.rationale = sanitize_character_markup(self.rationale, single_line=True)[:600].strip()
        if not self.name or not self.tagline or not self.core_persona:
            raise ValueError("Character proposal requires non-empty name, tagline, and core_persona.")
        return self


class GmCharacterProposal(BaseModel):
    """Non-mutating NPC creation confirmation card staged by Campaign Neuromancer."""

    id: str
    status: GmCodexProposalStatus = "pending"
    draft: GmCharacterProposalDraft
    duplicate_name_warning: str | None = None
    created_character_id: str | None = None
    resolved_at: str | None = None
    created_at: str = ""
    masked_secret: bool = False


class GmCharacterProposalConfirmRequest(BaseModel):
    """Request payload for `POST /api/campaigns/{id}/gm/character-proposals/{proposal_id}/confirm`."""

    proposal_message_id: str | None = Field(default=None, max_length=128)
    draft: GmCharacterProposalDraft | None = None


class GmCharacterProposalConfirmResponse(BaseModel):
    """Confirmed NPC creation response carrying updated proposal and slimmed campaign bundle."""

    bundle: CampaignStateBundle
    proposal: GmCharacterProposal


class GmChatMessage(BaseModel):
    """Persisted out-of-character GM Talk message anchored to a timeline branch."""

    id: str
    campaign_id: str
    anchor_turn_id: str | None = None
    role: Literal["user", "assistant"]
    content: str
    mentions: list[GmMentionRef] = Field(default_factory=list)
    sources: list[GmSourceRef] = Field(default_factory=list)
    proposals: list[GmCodexProposal] = Field(default_factory=list)
    movement_proposals: list[GmMovementProposal] = Field(default_factory=list)
    chapter_proposals: list[GmChapterProposal] = Field(default_factory=list)
    spatial_access_proposals: list[GmSpatialAccessProposal] = Field(default_factory=list)
    character_proposals: list[GmCharacterProposal] = Field(default_factory=list)
    created_at: str


class GmChatRequest(BaseModel):
    """Incoming GM Talk question and pinned entity references."""

    message: str = Field(..., min_length=1, max_length=8000)
    mentions: list[GmMentionRef] = Field(default_factory=list, max_length=10)
    model_override: GmModelOverride = "default"

    @field_validator("message")
    @classmethod
    def _validate_message_non_blank(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("GM message must not be empty.")
        return cleaned


class GmMessagesResponse(BaseModel):
    """Response payload for `GET /api/campaigns/{id}/gm/messages`."""

    messages: list[GmChatMessage] = Field(default_factory=list)
    unlock_lore: bool = False
    gm_model_role: GmModelRole = "primary"
    gm_model_name: str = ""
    gm_temperature: float = 0.5
    gm_max_tokens: int = 1024
    gm_tools_enabled: bool = False
    chapter_model_available: bool = False
    chapter_model_name: str = ""
    chapter_model_context_size: int | None = None
    chapter_model_warning: str | None = None


class GmMentionsResponse(BaseModel):
    """Response payload for `GET /api/campaigns/{id}/gm/mentions`."""

    items: list[GmMentionCandidate] = Field(default_factory=list)
