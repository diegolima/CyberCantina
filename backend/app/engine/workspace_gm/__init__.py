"""Out-of-campaign Global Workspace Neuromancer engine package."""

from __future__ import annotations

from app.engine.workspace_gm.asset_proposals import apply_asset_proposal, build_asset_proposal
from app.engine.workspace_gm.availability import evaluate_workspace_gm_availability
from app.engine.workspace_gm.config_proposals import apply_config_proposal, build_config_proposal
from app.engine.workspace_gm.config_registry import (
    CONFIG_SECTIONS,
    ConfigSectionSpec,
    get_config_section_spec,
    list_visible_config_sections,
    list_writable_config_sections,
    read_config_section,
)
from app.engine.workspace_gm.context_builder import (
    WorkspaceGmPreparedContext,
    apply_workspace_non_tool_fallback,
    build_workspace_gm_context,
    fence_untrusted_asset,
)
from app.engine.workspace_gm.mentions import search_workspace_gm_mentions
from app.engine.workspace_gm.note_proposals import apply_note_proposal, build_note_proposal
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalForbiddenError,
    ProposalNotFoundError,
    ProposalValidationError,
)
from app.engine.workspace_gm.tools import (
    MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN,
    MAX_WORKSPACE_GM_TOOL_ROUNDS,
    build_workspace_gm_tool_definitions,
    compute_tool_round_max_tokens,
    execute_workspace_gm_tool,
    execute_workspace_gm_tool_with_proposal,
    run_workspace_gm_tool_loop,
)

__all__ = [
    "CONFIG_SECTIONS",
    "ConfigSectionSpec",
    "MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN",
    "MAX_WORKSPACE_GM_TOOL_ROUNDS",
    "ProposalConflictError",
    "ProposalForbiddenError",
    "ProposalNotFoundError",
    "ProposalValidationError",
    "WorkspaceGmPreparedContext",
    "apply_asset_proposal",
    "apply_config_proposal",
    "apply_note_proposal",
    "apply_workspace_non_tool_fallback",
    "build_asset_proposal",
    "build_config_proposal",
    "build_note_proposal",
    "build_workspace_gm_context",
    "build_workspace_gm_tool_definitions",
    "compute_tool_round_max_tokens",
    "evaluate_workspace_gm_availability",
    "execute_workspace_gm_tool",
    "execute_workspace_gm_tool_with_proposal",
    "fence_untrusted_asset",
    "get_config_section_spec",
    "list_visible_config_sections",
    "list_writable_config_sections",
    "read_config_section",
    "run_workspace_gm_tool_loop",
    "search_workspace_gm_mentions",
]
