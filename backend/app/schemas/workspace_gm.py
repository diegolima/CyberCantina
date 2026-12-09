"""Leaf Pydantic v2 schemas for Global Workspace Neuromancer out-of-campaign assistant."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_WORKSPACE_GM_PINNED_MENTIONS = 10
MAX_WORKSPACE_HISTORY_MESSAGES = 12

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


class WorkspaceGmActiveContext(BaseModel):
    """Pinned subject representing an open modal or selected entity/settings section."""

    kind: WorkspaceGmActiveContextKind
    id: str = Field(..., min_length=1, max_length=256)
    label: str = Field(..., min_length=1, max_length=200)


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


class WorkspaceGmMentionsResponse(BaseModel):
    """Mention search payload."""

    items: list[WorkspaceGmMentionCandidate] = Field(default_factory=list)


class WorkspaceGmSourceRef(BaseModel):
    """Provenance chip attached to an assistant reply."""

    kind: WorkspaceGmMentionKind
    id: str
    label: str


class WorkspaceGmMessage(BaseModel):
    """Persisted Workspace Neuromancer chat turn message."""

    id: str
    user_id: str
    role: Literal["user", "assistant"]
    content: str
    active_context: WorkspaceGmActiveContext | None = None
    mentions: list[WorkspaceGmMentionRef] = Field(default_factory=list)
    sources: list[WorkspaceGmSourceRef] = Field(default_factory=list)
    proposals: list[dict[str, Any]] = Field(default_factory=list)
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
