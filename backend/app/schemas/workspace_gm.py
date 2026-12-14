"""Leaf Pydantic v2 schemas for Global Workspace Neuromancer out-of-campaign assistant."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_WORKSPACE_GM_PINNED_MENTIONS = 10
MAX_WORKSPACE_HISTORY_MESSAGES = 12
MAX_PROPOSALS_PER_TURN = 3
MAX_CHANGES_PER_PROPOSAL = 15
MAX_INLINE_EDIT_CHARS = 8000

WorkspaceGmActiveContextKind = Literal[
    "world",
    "character",
    "persona",
    "note",
    "settings_section",
]

WorkspaceGmMentionCategory = Literal[
    "worlds",
    "characters",
    "personas",
    "notes",
    "settings",
    "mechanics",
]

WorkspaceGmMentionKind = Literal[
    "world",
    "character",
    "persona",
    "note",
    "settings_section",
    "mechanic",
]

WorkspaceGmReasonCode = Literal[
    "ok",
    "no_model",
    "no_provider",
    "provider_disabled",
    "provider_unusable",
    "provider_unreachable",
    "provider_auth_error",
    "relay_disconnected",
    "unknown",
]

WorkspaceGmProviderTransport = Literal["server", "browser_relay", "legacy"]

WorkspaceGmProposalDomain = Literal["asset", "note", "config"]

WorkspaceGmProposalTargetKind = Literal[
    "world",
    "character",
    "persona",
    "note",
    "settings_section",
]

WorkspaceGmProposalOperation = Literal["update", "create"]

WorkspaceGmProposalStatus = Literal[
    "pending",
    "applied",
    "partially_applied",
    "dismissed",
]

WorkspaceGmChangeOp = Literal["set", "add_item", "update_item", "remove_item"]

WorkspaceGmChangeValueKind = Literal[
    "string",
    "multiline",
    "number",
    "boolean",
    "string_list",
    "object",
]

WorkspaceGmChangeItemStatus = Literal["pending", "applied", "skipped"]


class WorkspaceGmActiveContext(BaseModel):
    """Pinned subject representing an open modal or selected entity/settings section."""

    kind: WorkspaceGmActiveContextKind
    id: str = Field(..., min_length=1, max_length=256)
    label: str = Field(..., min_length=1, max_length=200)
    world_id: str | None = Field(default=None, max_length=256)
    world_name: str | None = Field(default=None, max_length=200)


class WorkspaceGmMentionRef(BaseModel):
    """Structured `@` mention reference pinned to a Workspace Neuromancer prompt."""

    kind: WorkspaceGmMentionKind
    id: str = Field(..., min_length=1, max_length=256)
    label: str = Field(..., min_length=1, max_length=200)


class WorkspaceGmMentionCandidate(BaseModel):
    """Autocomplete candidate returned by `GET /api/workspace/gm/mentions`."""

    kind: WorkspaceGmMentionKind
    id: str
    label: str
    subtitle: str = ""
    badge: str | None = None


class WorkspaceGmMentionsResponse(BaseModel):
    """Mention search payload."""

    items: list[WorkspaceGmMentionCandidate] = Field(default_factory=list)


class WorkspaceGmSourceRef(BaseModel):
    """Provenance chip attached to an assistant reply."""

    kind: WorkspaceGmMentionKind
    id: str
    label: str


class WorkspaceGmChangeItem(BaseModel):
    """One atomic selectable field or structured entry diff inside a proposal card."""

    change_id: str = Field(..., min_length=1, max_length=64)
    field_path: str = Field(..., min_length=1, max_length=120)
    op: WorkspaceGmChangeOp
    label: str = Field(..., min_length=1, max_length=160)
    target_id: str | None = None
    parent_id: str | None = None
    value_kind: WorkspaceGmChangeValueKind
    before: Any = None
    after: Any = None
    editable_inline: bool = True
    allowed_values: list[str] | None = None
    min_value: float | None = None
    max_value: float | None = None
    nullable: bool = False
    rationale: str = ""
    item_status: WorkspaceGmChangeItemStatus = "pending"


class WorkspaceGmProposal(BaseModel):
    """Batched change proposal card scoped to one target asset, note, or settings section."""

    proposal_id: str = Field(..., min_length=1, max_length=64)
    domain: WorkspaceGmProposalDomain
    target_kind: WorkspaceGmProposalTargetKind
    operation: WorkspaceGmProposalOperation = "update"
    target_id: str | None = None
    target_label: str = Field(..., min_length=1, max_length=200)
    target_scope: Literal["library", "world_bundled"] | None = None
    target_world_id: str | None = None
    target_world_name: str | None = None
    summary: str = Field(..., min_length=1, max_length=500)
    will_fork_cow: bool = False
    campaigns_using: int = 0
    base_snapshot_hash: str = ""
    base_version: int | None = None
    base_updated_at: str | None = None
    status: WorkspaceGmProposalStatus = "pending"
    changes: list[WorkspaceGmChangeItem] = Field(default_factory=list)
    applied_at: str | None = None
    applied_target_id: str | None = None
    applied_change_ids: list[str] = Field(default_factory=list)


class WorkspaceGmProposalApplyRequest(BaseModel):
    """User selection and optional inline overrides submitted when clicking Apply Selected."""

    selected_change_ids: list[str] = Field(..., min_length=1, max_length=MAX_CHANGES_PER_PROPOSAL)
    edited_values: dict[str, Any] = Field(default_factory=dict)


class WorkspaceGmProposalApplyResponse(BaseModel):
    """Result returned after atomically committing selected proposal changes."""

    message_id: str
    proposal: WorkspaceGmProposal
    forked: bool = False
    target_kind: WorkspaceGmProposalTargetKind
    target_id: str
    updated_asset: dict[str, Any] = Field(default_factory=dict)


class WorkspaceGmProposalActionResponse(BaseModel):
    """Result returned after dismissing a proposal card."""

    message_id: str
    proposal: WorkspaceGmProposal


class WorkspaceGmMessage(BaseModel):
    """Persisted Workspace Neuromancer chat turn message."""

    id: str
    user_id: str
    role: Literal["user", "assistant"]
    content: str
    active_context: WorkspaceGmActiveContext | None = None
    mentions: list[WorkspaceGmMentionRef] = Field(default_factory=list)
    sources: list[WorkspaceGmSourceRef] = Field(default_factory=list)
    proposals: list[WorkspaceGmProposal] = Field(default_factory=list)
    created_at: str


class WorkspaceGmStatusResponse(BaseModel):
    """Effective GM model availability and configuration summary for Workspace Neuromancer."""

    available: bool
    reason_code: WorkspaceGmReasonCode
    detail: str
    gm_model_role: Literal["primary", "clerk"] = "primary"
    gm_model_name: str = ""
    gm_temperature: float = 0.5
    gm_max_tokens: int = 1024
    gm_tools_enabled: bool = False
    provider_id: str | None = None
    provider_type: str | None = None
    provider_transport: WorkspaceGmProviderTransport = "server"
    relay_connected: bool = False


class WorkspaceGmMessagesResponse(BaseModel):
    """Full Workspace Neuromancer history plus active GM status & model summary."""

    messages: list[WorkspaceGmMessage] = Field(default_factory=list)
    status: WorkspaceGmStatusResponse


class WorkspaceGmChatRequest(BaseModel):
    """Request payload for streaming a Workspace Neuromancer response."""

    message: str = Field(..., min_length=1, max_length=4000)
    active_context: WorkspaceGmActiveContext | None = None
    mentions: list[WorkspaceGmMentionRef] = Field(
        default_factory=list,
        max_length=MAX_WORKSPACE_GM_PINNED_MENTIONS,
    )
