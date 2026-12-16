"""Out-of-character Neuromancer GM Talk engine: mention search, 3-layer spoiler gating, and hybrid RAG."""

from __future__ import annotations

from app.engine.gm_talk.context_builder import (
    GmPreparedContext,
    apply_non_tool_mechanics_fallback,
    build_gm_context_and_messages,
    build_offline_gm_reply,
    is_offline_fallback_enabled,
)
from app.engine.gm_talk.filtering_and_visibility import (
    ReasoningTagStreamFilter,
    _BranchVisibility,
    _collapse_inline,
    _compute_branch_visibility,
    _container_breadcrumb,
    _estimate_tokens,
    _is_lore_visible,
    _visible_location_exits_for_gm,
    is_party_visible_to_gm,
    is_turn_visible_to_gm,
    logger,
    strip_reasoning_blocks,
    strip_unreceived_whispers_from_user_message,
    visible_party_member_ids,
)
from app.engine.gm_talk.mentions import search_gm_mentions
from app.engine.gm_talk.serialization import (
    _format_character_detail,
    _format_turn_prose_snippet,
    _serialize_pinned_mention,
)

__all__ = [
    "GmPreparedContext",
    "ReasoningTagStreamFilter",
    "_BranchVisibility",
    "_collapse_inline",
    "_compute_branch_visibility",
    "_container_breadcrumb",
    "_estimate_tokens",
    "_format_character_detail",
    "_format_turn_prose_snippet",
    "_is_lore_visible",
    "_serialize_pinned_mention",
    "_visible_location_exits_for_gm",
    "apply_non_tool_mechanics_fallback",
    "build_gm_context_and_messages",
    "build_offline_gm_reply",
    "is_offline_fallback_enabled",
    "is_party_visible_to_gm",
    "is_turn_visible_to_gm",
    "logger",
    "search_gm_mentions",
    "strip_reasoning_blocks",
    "strip_unreceived_whispers_from_user_message",
    "visible_party_member_ids",
]
