"""Tool dispatch execution and bounded multi-round GM Talk tool orchestration loop."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
import logging
from typing import Any

from app.config import ModelProfile
from app.db.repository import CantinaRepository
from app.engine.gm_talk import (
    GmPreparedContext,
    _BranchVisibility,
    _compute_branch_visibility,
    _is_lore_visible,
    strip_reasoning_blocks,
)
from app.engine.gm_tools.definitions import (
    GM_MECHANICS_TOOL_DEFINITION,
    GM_TOOLS_MECHANICS_ADDENDUM,
    GM_TOOLS_SYSTEM_ADDENDUM,
    GM_TOOL_DEFINITIONS,
    MAX_GM_TOOL_CALLS_PER_TURN,
    MAX_GM_TOOL_ROUNDS,
    _dedupe_sources,
    _facade_attr,
    describe_gm_tool_status,
)
from app.engine.gm_tools.movement_proposals import _tool_propose_movement_plan
from app.engine.gm_tools.movement_queries import _tool_get_movement_plans
from app.engine.gm_tools.world_and_turns import (
    _tool_get_campaign_entity,
    _tool_get_campaign_turns,
    _tool_get_world_codex_entry,
    _tool_lookup_game_rules,
    _tool_propose_world_lore_entry,
    _tool_search_campaign_turns,
    _tool_search_world_codex,
)
from app.engine.llm_client import ToolsUnsupportedError, llm_client
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.schemas.gm import GmCodexProposal, GmMovementProposal, GmSourceRef
from app.schemas.llm_tools import LlmToolCall
from app.schemas.turn import CampaignStateBundle
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.gm_tools")


async def execute_gm_tool(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    base_world_ids: set[str],
    call: LlmToolCall,
    emitted_proposals: list[GmCodexProposal | GmMovementProposal],
) -> tuple[dict[str, Any], list[GmSourceRef], GmCodexProposal | GmMovementProposal | None]:
    """Execute one GM tool strictly against the active branch and `unlock_lore` spoiler rules."""
    name = call.name
    args = call.arguments or {}
    visible_world_nodes = [ln for ln in bundle.world_lore_nodes if _is_lore_visible(ln, vis)]

    if name == "search_world_codex":
        return await _tool_search_world_codex(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_world_ids,
            visible_world_nodes=visible_world_nodes,
            args=args,
        )
    if name == "get_world_codex_entry":
        return _tool_get_world_codex_entry(
            base_world_ids=base_world_ids,
            visible_world_nodes=visible_world_nodes,
            args=args,
        )
    if name == "search_campaign_turns":
        return _tool_search_campaign_turns(bundle=bundle, vis=vis, args=args)
    if name == "get_campaign_turns":
        return _tool_get_campaign_turns(bundle=bundle, vis=vis, args=args)
    if name == "get_campaign_entity":
        return _tool_get_campaign_entity(repo, bundle=bundle, vis=vis, args=args)
    if name == "propose_world_lore_entry":
        return _tool_propose_world_lore_entry(
            vis=vis,
            base_world_ids=base_world_ids,
            visible_world_nodes=visible_world_nodes,
            args=args,
            emitted_proposals=emitted_proposals,
        )
    if name == "lookup_game_rules":
        return _tool_lookup_game_rules(args=args)
    if name == "get_movement_plans":
        return _tool_get_movement_plans(repo, bundle=bundle, vis=vis, args=args)
    if name == "propose_movement_plan":
        return _tool_propose_movement_plan(
            repo,
            bundle=bundle,
            vis=vis,
            args=args,
            emitted_proposals=emitted_proposals,
        )
    return {"error": f"Unknown tool '{name}'."}, [], None


def _build_synthesis_messages(
    prep_messages: list[dict[str, str]],
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]],
) -> list[dict[str, str]]:
    """Build plain wire-safe messages for `stream_chat` fallback synthesis without tool roles."""
    plain_messages: list[dict[str, str]] = [
        {
            "role": str(m.get("role") or "user"),
            "content": str(m.get("content") or ""),
        }
        for m in prep_messages
    ]
    if not tool_trace:
        return plain_messages

    lines: list[str] = [
        "=== RETRIEVED TOOL FINDINGS FOR FINAL REPLY ===",
        "Summarize these findings directly in plain prose for the player. "
        "Do NOT output raw tool-call JSON. "
        "If `propose_world_lore_entry` or `propose_movement_plan` succeeded, tell the player the draft card is ready for review and confirmation (never claim it is already saved).",
    ]
    total_chars = sum(len(line) for line in lines) + 2
    max_total_chars = 5500
    for idx, (tool_name, tool_args, tool_out) in enumerate(tool_trace, start=1):
        try:
            args_str = json.dumps(tool_args, ensure_ascii=False)
        except Exception:
            args_str = "{}"
        if len(args_str) > 200:
            args_str = args_str[:197] + "…"
        try:
            out_str = json.dumps(tool_out, ensure_ascii=False)
        except Exception:
            out_str = "{}"
        out_limit = 1800 if tool_name == "lookup_game_rules" else 750
        if len(out_str) > out_limit:
            out_str = out_str[: out_limit - 3] + "…"
        entry = f"[{idx}] {tool_name}({args_str}) -> {out_str}"
        if total_chars + len(entry) + 1 > max_total_chars:
            lines.append("[Additional earlier tool outputs truncated for context budget.]")
            break
        lines.append(entry)
        total_chars += len(entry) + 1

    plain_messages.append({"role": "system", "content": "\n".join(lines)})
    return plain_messages


async def run_gm_tool_loop(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    prep: GmPreparedContext,
    gm_profile: ModelProfile,
    llm_client_override: Any | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """Run bounded tool-calling rounds for Neuromancer, yielding progress, proposals, and final output."""
    active_llm = llm_client_override or _facade_attr("llm_client", llm_client)
    max_rounds = int(_facade_attr("MAX_GM_TOOL_ROUNDS", MAX_GM_TOOL_ROUNDS))
    max_calls = int(_facade_attr("MAX_GM_TOOL_CALLS_PER_TURN", MAX_GM_TOOL_CALLS_PER_TURN))
    vis = _compute_branch_visibility(bundle)
    base_world_ids = repo.get_base_world_lore_ids(bundle.campaign.world_id)

    active_tools = (
        [*GM_TOOL_DEFINITIONS, GM_MECHANICS_TOOL_DEFINITION]
        if prep.mechanics_active
        else GM_TOOL_DEFINITIONS
    )
    addendum = (
        f"{GM_TOOLS_SYSTEM_ADDENDUM}\n{GM_TOOLS_MECHANICS_ADDENDUM}"
        if prep.mechanics_active
        else GM_TOOLS_SYSTEM_ADDENDUM
    )

    convo_messages: list[dict[str, Any]] = [dict(m) for m in prep.messages]
    if convo_messages and convo_messages[0].get("role") == "system":
        convo_messages[0] = {
            "role": "system",
            "content": f"{convo_messages[0]['content']}\n\n{addendum}",
        }

    emitted_proposals: list[GmCodexProposal | GmMovementProposal] = []
    extra_sources: list[GmSourceRef] = []
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    total_tool_calls = 0

    for round_idx in range(max_rounds):
        try:
            result = await active_llm.complete_with_tools(
                convo_messages,
                active_tools,
                profile=gm_profile,
                disable_reasoning=True,
            )
        except ToolsUnsupportedError:
            if round_idx == 0:
                raise
            logger.info(
                "GM tools rejected mid-loop for campaign '%s'; falling back to final stream.",
                sanitize_log_value(bundle.campaign.id),
            )
            break
        except (RelayUnavailableError, RelayRemoteError):
            raise

        if not result.tool_calls:
            clean_text = strip_reasoning_blocks(result.content or "")
            yield ("extra_sources", _dedupe_sources(extra_sources))
            yield ("proposals", [p for p in emitted_proposals if isinstance(p, GmCodexProposal)])
            yield (
                "movement_proposals",
                [p for p in emitted_proposals if isinstance(p, GmMovementProposal)],
            )
            yield ("final_text", clean_text)
            return

        convo_messages.append(
            {
                "role": "assistant",
                "content": result.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": tc.arguments},
                    }
                    for tc in result.tool_calls
                ],
            }
        )

        for tc in result.tool_calls:
            if total_tool_calls >= max_calls:
                convo_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": json.dumps(
                            {"error": "Tool call budget for this turn reached; summarize what you know now."}
                        ),
                    }
                )
                continue

            total_tool_calls += 1
            label = describe_gm_tool_status(tc.name, tc.arguments)
            yield ("tool_status", {"tool_name": tc.name, "label": label, "phase": "running"})
            active_exec = _facade_attr("execute_gm_tool", execute_gm_tool)
            tool_out, tool_sources, maybe_prop = await active_exec(
                repo,
                bundle=bundle,
                vis=vis,
                base_world_ids=base_world_ids,
                call=tc,
                emitted_proposals=emitted_proposals,
            )
            extra_sources.extend(tool_sources)
            tool_trace.append((tc.name, dict(tc.arguments or {}), tool_out))
            if maybe_prop is not None:
                emitted_proposals.append(maybe_prop)
            convo_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": json.dumps(tool_out),
                }
            )
            yield ("tool_status", {"tool_name": tc.name, "label": label, "phase": "done"})

    yield ("extra_sources", _dedupe_sources(extra_sources))
    yield ("proposals", [p for p in emitted_proposals if isinstance(p, GmCodexProposal)])
    yield (
        "movement_proposals",
        [p for p in emitted_proposals if isinstance(p, GmMovementProposal)],
    )
    yield ("fallback_stream", _build_synthesis_messages(prep.messages, tool_trace))
