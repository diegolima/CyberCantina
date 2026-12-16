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
    _estimate_tokens,
    _is_lore_visible,
    strip_reasoning_blocks,
)
from app.engine.gm_tools.chapter_tools import (
    _tool_get_campaign_chapter,
    _tool_propose_chapter_update,
)
from app.engine.gm_tools.character_tools import _tool_propose_campaign_npc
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
from app.engine.gm_tools.spatial_access_tools import (
    _tool_get_spatial_access,
    _tool_propose_spatial_access_change,
)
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
from app.schemas.gm import (
    GmChapterProposal,
    GmCharacterProposal,
    GmCodexProposal,
    GmMovementProposal,
    GmSourceRef,
    GmSpatialAccessProposal,
)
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
    emitted_proposals: list[
        GmCodexProposal
        | GmMovementProposal
        | GmChapterProposal
        | GmSpatialAccessProposal
        | GmCharacterProposal
    ],
) -> tuple[
    dict[str, Any],
    list[GmSourceRef],
    GmCodexProposal
    | GmMovementProposal
    | GmChapterProposal
    | GmSpatialAccessProposal
    | GmCharacterProposal
    | None,
]:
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
    if name == "get_campaign_chapter":
        return _tool_get_campaign_chapter(bundle=bundle, args=args)
    if name == "propose_chapter_update":
        return _tool_propose_chapter_update(
            bundle=bundle,
            args=args,
            emitted_proposals=emitted_proposals,
        )
    if name == "get_spatial_access":
        return _tool_get_spatial_access(repo, bundle=bundle, vis=vis, args=args)
    if name == "propose_spatial_access_change":
        return _tool_propose_spatial_access_change(
            repo,
            bundle=bundle,
            vis=vis,
            args=args,
            emitted_proposals=emitted_proposals,
        )
    if name == "propose_campaign_npc":
        return _tool_propose_campaign_npc(
            bundle=bundle,
            vis=vis,
            args=args,
            emitted_proposals=emitted_proposals,
        )
    return {"error": f"Unknown tool '{name}'."}, [], None


def _build_loop_completion_events(
    emitted_proposals: list[
        GmCodexProposal
        | GmMovementProposal
        | GmChapterProposal
        | GmSpatialAccessProposal
        | GmCharacterProposal
    ],
    extra_sources: list[GmSourceRef],
    chapter_tool_used: bool,
) -> list[tuple[str, Any]]:
    return [
        ("extra_sources", _dedupe_sources(extra_sources)),
        ("proposals", [p for p in emitted_proposals if isinstance(p, GmCodexProposal)]),
        ("movement_proposals", [p for p in emitted_proposals if isinstance(p, GmMovementProposal)]),
        ("chapter_proposals", [p for p in emitted_proposals if isinstance(p, GmChapterProposal)]),
        (
            "spatial_access_proposals",
            [p for p in emitted_proposals if isinstance(p, GmSpatialAccessProposal)],
        ),
        (
            "character_proposals",
            [p for p in emitted_proposals if isinstance(p, GmCharacterProposal)],
        ),
        ("chapter_tool_used", chapter_tool_used),
    ]


def compute_gm_tool_round_max_tokens(
    gm_profile: ModelProfile,
    messages: list[dict[str, Any]],
) -> int:
    """Apply bounded tool-round output floor min(max(gm_max_tokens, 4096), 8192) clamped to context headroom."""
    target = min(max(int(gm_profile.max_tokens), 4096), 8192)
    ctx_size = gm_profile.context_size
    if ctx_size is not None and ctx_size > 0:
        est_prompt = sum(_estimate_tokens(str(m.get("content") or "")) + 8 for m in messages)
        headroom = max(256, int(ctx_size) - max(0, est_prompt) - 128)
        return min(target, headroom)
    return target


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
        "If `propose_world_lore_entry`, `propose_movement_plan`, `propose_chapter_update`, `propose_spatial_access_change`, or `propose_campaign_npc` succeeded, tell the player the draft/diff card is ready for review and confirmation (never claim it is already saved).",
    ]
    total_chars = sum(len(line) for line in lines) + 2
    has_dense_chapter_or_turn = any(
        t[0] in ("get_campaign_chapter", "get_campaign_turns") for t in tool_trace
    )
    max_total_chars = 9000 if has_dense_chapter_or_turn else 5500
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
        if tool_name in ("get_campaign_chapter", "get_campaign_turns"):
            out_limit = 3500
        elif tool_name == "lookup_game_rules":
            out_limit = 1800
        else:
            out_limit = 750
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

    emitted_proposals: list[
        GmCodexProposal | GmMovementProposal | GmChapterProposal | GmSpatialAccessProposal
    ] = []
    extra_sources: list[GmSourceRef] = []
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    total_tool_calls = 0
    chapter_tool_used = False

    for round_idx in range(max_rounds):
        tool_round_profile = gm_profile.model_copy(
            update={"max_tokens": compute_gm_tool_round_max_tokens(gm_profile, convo_messages)}
        )
        try:
            result = await active_llm.complete_with_tools(
                convo_messages,
                active_tools,
                profile=tool_round_profile,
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
            for ev in _build_loop_completion_events(
                emitted_proposals, extra_sources, chapter_tool_used
            ):
                yield ev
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
            if tc.name in ("get_campaign_chapter", "propose_chapter_update"):
                chapter_tool_used = True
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

    for ev in _build_loop_completion_events(
        emitted_proposals, extra_sources, chapter_tool_used
    ):
        yield ev
    yield ("fallback_stream", _build_synthesis_messages(prep.messages, tool_trace))
