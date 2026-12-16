"""Spoiler-gated read-only campaign tools, World Codex proposal tool, and bounded GM tool loop."""

from __future__ import annotations

from app.engine.gm_tools.chapter_proposals import (
    ChapterProposalConflictError,
    ChapterProposalError,
    ChapterProposalValidationError,
    apply_chapter_proposal_changes,
    compute_chapter_snapshot_hash,
)
from app.engine.gm_tools.character_tools import (
    check_campaign_duplicate_npc_warning,
    mask_gm_character_proposals_for_player,
)
from app.engine.gm_tools.definitions import (
    GM_MECHANICS_TOOL_DEFINITION,
    GM_TOOLS_MECHANICS_ADDENDUM,
    GM_TOOLS_SYSTEM_ADDENDUM,
    GM_TOOL_DEFINITIONS,
    MAX_GM_PROPOSALS_PER_TURN,
    MAX_GM_TOOL_CALLS_PER_TURN,
    MAX_GM_TOOL_ROUNDS,
    describe_gm_tool_status,
)
from app.engine.gm_tools.loop import (
    compute_gm_tool_round_max_tokens,
    execute_gm_tool,
    logger,
    run_gm_tool_loop,
)
from app.engine.gm_tools.movement_queries import mask_gm_movement_proposals_for_player
from app.engine.gm_tools.spatial_access_tools import mask_gm_spatial_access_proposals_for_player
from app.engine.llm_client import llm_client
from app.schemas.llm_tools import LlmToolCall

__all__ = [
    "ChapterProposalConflictError",
    "ChapterProposalError",
    "ChapterProposalValidationError",
    "GM_MECHANICS_TOOL_DEFINITION",
    "GM_TOOLS_MECHANICS_ADDENDUM",
    "GM_TOOLS_SYSTEM_ADDENDUM",
    "GM_TOOL_DEFINITIONS",
    "LlmToolCall",
    "MAX_GM_PROPOSALS_PER_TURN",
    "MAX_GM_TOOL_CALLS_PER_TURN",
    "MAX_GM_TOOL_ROUNDS",
    "apply_chapter_proposal_changes",
    "check_campaign_duplicate_npc_warning",
    "compute_chapter_snapshot_hash",
    "compute_gm_tool_round_max_tokens",
    "describe_gm_tool_status",
    "execute_gm_tool",
    "llm_client",
    "logger",
    "mask_gm_character_proposals_for_player",
    "mask_gm_movement_proposals_for_player",
    "mask_gm_spatial_access_proposals_for_player",
    "run_gm_tool_loop",
]
