"""Compact read-only tool definitions, RBAC-enforced executors, and bounded tool loop for Workspace Neuromancer."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from app.config import AppSettings, ModelProfile
from app.db.repository import CantinaRepository
from app.engine.game_mechanics import (
    format_mechanics_tool_result,
    get_subcategory_map,
    load_mechanics_catalog,
    search_mechanics_articles,
)
from app.engine.gm_talk import strip_reasoning_blocks
from app.engine.llm_client import ToolsUnsupportedError, llm_client
from app.engine.workspace_gm.config_registry import (
    list_visible_config_sections,
    read_config_section,
)
from app.engine.workspace_gm.context_builder import (
    WorkspaceGmPreparedContext,
    fence_untrusted_asset,
    serialize_character_detail,
    serialize_note_detail,
    serialize_persona_detail,
    serialize_world_overview,
)
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.schemas.auth import UserProfile
from app.schemas.llm_tools import LlmToolCall, LlmToolDefinition
from app.schemas.workspace_gm import WorkspaceGmSourceRef
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.workspace_gm")

MAX_WORKSPACE_GM_TOOL_ROUNDS = 4
MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN = 6

WORKSPACE_GM_TOOLS_ADDENDUM = (
    "=== WORKSPACE TOOLS POLICY (PHASE 1 READ-ONLY) ===\n"
    "- You have 4 read-only tools: `list_workspace_assets`, `get_asset`, `get_config_section`, and `lookup_game_rules`.\n"
    "- Call tools when details are not already present in active context or pinned references.\n"
    "- Phase 1 has NO write/edit tools: never claim you saved or changed a World, Character, Persona, Note, or setting."
)


def compute_tool_round_max_tokens(
    gm_profile: ModelProfile,
    estimated_prompt_tokens: int,
) -> int:
    """Apply bounded tool-round output floor min(max(gm_max_tokens, 2048), 4096) clamped to context_size."""
    target = min(max(int(gm_profile.max_tokens), 2048), 4096)
    ctx_size = gm_profile.context_size
    if ctx_size is not None and ctx_size > 0:
        headroom = max(256, int(ctx_size) - max(0, int(estimated_prompt_tokens)) - 128)
        return min(target, headroom)
    return target


def build_workspace_gm_tool_definitions(*, is_admin: bool) -> list[LlmToolDefinition]:
    """Build the compact 4-tool read-only tool catalog scoped to the caller's role."""
    visible_sections = [s.id for s in list_visible_config_sections(is_admin=is_admin)]
    return [
        LlmToolDefinition(
            name="list_workspace_assets",
            description="List saved Worlds, Characters, Personas, or Notes owned by the current user.",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["world", "character", "persona", "note"],
                        "description": "Optional asset category filter.",
                    },
                    "query": {"type": "string", "description": "Optional substring search filter."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 12},
                },
                "required": [],
            },
        ),
        LlmToolDefinition(
            name="get_asset",
            description="Inspect a saved World, Character, Persona, or Note owned by the current user.",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["world", "character", "persona", "note"]},
                    "id_or_name": {"type": "string", "description": "Exact ID or name/title."},
                    "section": {
                        "type": "string",
                        "enum": ["overview", "rules", "lore", "map"],
                        "default": "overview",
                        "description": "For worlds, choose 'overview', 'rules', 'lore', or 'map'.",
                    },
                },
                "required": ["kind", "id_or_name"],
            },
        ),
        LlmToolDefinition(
            name="get_config_section",
            description="Read one permitted CyberCantina configuration section for the current user's role.",
            parameters={
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": visible_sections,
                        "description": "Configuration section ID to inspect.",
                    }
                },
                "required": ["section"],
            },
        ),
        LlmToolDefinition(
            name="lookup_game_rules",
            description="Look up CyberCantina game/engine mechanics (CARE, d20, /choice, parties, memory, Neuromancer).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Mechanics topic or keyword."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 3, "default": 2},
                },
                "required": ["query"],
            },
        ),
    ]


def _describe_tool_status(name: str, args: dict[str, Any] | None) -> str:
    payload = args or {}
    if name == "list_workspace_assets":
        kind = str(payload.get("kind") or "workspace assets")
        return f"Listing {kind}…"
    if name == "get_asset":
        target = str(payload.get("id_or_name") or payload.get("kind") or "asset")
        return f"Inspecting {target[:40]}…"
    if name == "get_config_section":
        sec = str(payload.get("section") or "settings")
        return f"Checking {sec}…"
    if name == "lookup_game_rules":
        return "Checking Game Mechanics…"
    return f"Running {name}…"


def _find_by_id_or_name(items: list[Any], query: str, attr: str = "name") -> Any | None:
    q = query.strip()
    q_cf = q.casefold()
    for item in items:
        if getattr(item, "id", "") == q:
            return item
    for item in items:
        if (getattr(item, attr, "") or "").strip().casefold() == q_cf:
            return item
    for item in items:
        if q_cf and q_cf in (getattr(item, attr, "") or "").casefold():
            return item
    return None


def _exec_list_assets(
    repo: CantinaRepository,
    user: UserProfile,
    args: dict[str, Any],
) -> dict[str, Any]:
    kind = args.get("kind")
    q_cf = str(args.get("query") or "").strip().casefold()
    limit = max(1, min(int(args.get("limit") or 12), 25))
    results: list[dict[str, str]] = []

    if kind in (None, "world"):
        for w in repo.list_worlds(owner_id=user.id):
            if not q_cf or q_cf in w.name.casefold() or q_cf in w.global_rules.genre.casefold():
                results.append({"kind": "world", "id": w.id, "label": w.name, "meta": w.global_rules.genre})
    if kind in (None, "character"):
        for c in repo.list_characters(owner_id=user.id):
            if not q_cf or q_cf in c.name.casefold() or q_cf in c.tagline.casefold():
                results.append({"kind": "character", "id": c.id, "label": c.name, "meta": c.tagline[:60]})
    if kind in (None, "persona"):
        for p in repo.list_personas(owner_id=user.id):
            if not q_cf or q_cf in p.name.casefold() or q_cf in p.tagline.casefold():
                results.append({"kind": "persona", "id": p.id, "label": p.name, "meta": p.tagline[:60]})
    if kind in (None, "note"):
        for n in repo.list_user_notes(user.id):
            title = n.title or "(Untitled Note)"
            if not q_cf or q_cf in title.casefold() or q_cf in n.content.casefold():
                results.append({"kind": "note", "id": n.id, "label": title, "meta": ", ".join(n.tags[:3])})
    return {"items": results[:limit], "total_matched": len(results)}


def _exec_get_asset(
    repo: CantinaRepository,
    user: UserProfile,
    args: dict[str, Any],
) -> tuple[dict[str, Any], list[WorkspaceGmSourceRef]]:
    kind = str(args.get("kind") or "")
    query = str(args.get("id_or_name") or "").strip()
    section = str(args.get("section") or "overview")
    if not query:
        return {"error": "Missing asset id_or_name."}, []

    if kind == "world":
        rec = _find_by_id_or_name(repo.list_worlds(owner_id=user.id), query)
        if rec is None:
            return {"error": "World not found."}, []
        full = repo.get_world(rec.id, owner_id=user.id)
        data = serialize_world_overview(full, section=section)
        return (
            {"fenced_asset": fence_untrusted_asset("world", full.name, data)},
            [WorkspaceGmSourceRef(kind="world", id=full.id, label=full.name)],
        )
    if kind == "character":
        rec = _find_by_id_or_name(repo.list_characters(owner_id=user.id), query)
        if rec is None:
            return {"error": "Character not found."}, []
        full = repo.get_character(rec.id, owner_id=user.id)
        return (
            {"fenced_asset": fence_untrusted_asset("character", full.name, serialize_character_detail(full))},
            [WorkspaceGmSourceRef(kind="character", id=full.id, label=full.name)],
        )
    if kind == "persona":
        rec = _find_by_id_or_name(repo.list_personas(owner_id=user.id), query)
        if rec is None:
            return {"error": "Persona not found."}, []
        full = repo.get_persona(rec.id, owner_id=user.id)
        return (
            {"fenced_asset": fence_untrusted_asset("persona", full.name, serialize_persona_detail(full))},
            [WorkspaceGmSourceRef(kind="persona", id=full.id, label=full.name)],
        )
    if kind == "note":
        rec = _find_by_id_or_name(repo.list_user_notes(user.id), query, attr="title")
        if rec is None:
            return {"error": "Note not found."}, []
        label = rec.title.strip() or "(Untitled Note)"
        return (
            {"fenced_asset": fence_untrusted_asset("note", label, serialize_note_detail(rec))},
            [WorkspaceGmSourceRef(kind="note", id=rec.id, label=label)],
        )
    return {"error": "Unsupported asset kind."}, []


def execute_workspace_gm_tool(
    repo: CantinaRepository,
    *,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    call: LlmToolCall,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
) -> tuple[dict[str, Any], list[WorkspaceGmSourceRef]]:
    """Execute one read-only Workspace Neuromancer tool strictly within user/role permissions."""
    args = call.arguments or {}
    if call.name == "list_workspace_assets":
        return _exec_list_assets(repo, user, args), []
    if call.name == "get_asset":
        return _exec_get_asset(repo, user, args)
    if call.name == "get_config_section":
        section = str(args.get("section") or "")
        try:
            res = read_config_section(
                section,
                user=user,
                eff=eff,
                app_settings=app_settings,
                repo=repo,
                effective_dispatch_mode=effective_dispatch_mode,
                effective_disclosure_mode=effective_disclosure_mode,
            )
            return res, [
                WorkspaceGmSourceRef(kind="settings_section", id=res["section"], label=res["label"])
            ]
        except PermissionError:
            return {"error": "Permission denied for this configuration section."}, []
        except KeyError:
            return {"error": "Unknown configuration section."}, []
    if call.name == "lookup_game_rules":
        query = str(args.get("query") or "").strip()
        limit = max(1, min(int(args.get("limit") or 2), 3))
        if not query:
            return {"error": "Missing mechanics query."}, []
        hits = search_mechanics_articles(query, limit=limit, min_score=1)
        articles = [art for _, art in hits]
        catalog = load_mechanics_catalog()
        payload = format_mechanics_tool_result(articles, get_subcategory_map(), len(catalog.articles))
        sources = [
            WorkspaceGmSourceRef(kind="mechanic", id=art.id, label=art.title) for art in articles
        ]
        return payload, sources
    return {"error": f"Unknown tool '{call.name}'."}, []


def _dedupe_sources(sources: list[WorkspaceGmSourceRef]) -> list[WorkspaceGmSourceRef]:
    seen: set[tuple[str, str]] = set()
    out: list[WorkspaceGmSourceRef] = []
    for src in sources:
        key = (src.kind, src.id)
        if key not in seen:
            seen.add(key)
            out.append(src)
    return out


def _build_synthesis_messages(
    prep_messages: list[dict[str, str]],
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]],
) -> list[dict[str, str]]:
    plain = [{"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")} for m in prep_messages]
    if not tool_trace:
        return plain
    lines = [
        "=== RETRIEVED TOOL FINDINGS FOR FINAL REPLY ===",
        "Summarize these findings directly in plain prose. Do NOT output raw tool JSON.",
    ]
    total_chars = sum(len(ln) for ln in lines)
    for idx, (name, t_args, t_out) in enumerate(tool_trace, start=1):
        out_str = json.dumps(t_out, ensure_ascii=False)
        if len(out_str) > 1400:
            out_str = out_str[:1397] + "..."
        entry = f"[{idx}] {name}({json.dumps(t_args, ensure_ascii=False)[:180]}) -> {out_str}"
        if total_chars + len(entry) > 5500:
            break
        lines.append(entry)
        total_chars += len(entry)
    plain.append({"role": "system", "content": "\n".join(lines)})
    return plain


async def run_workspace_gm_tool_loop(
    repo: CantinaRepository,
    *,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    prep: WorkspaceGmPreparedContext,
    gm_profile: ModelProfile,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
    llm_client_override: Any | None = None,
) -> AsyncIterator[tuple[str, Any]]:
    """Run bounded tool-calling rounds for Workspace Neuromancer."""
    active_llm = llm_client_override or llm_client
    tools = build_workspace_gm_tool_definitions(is_admin=(user.role == "admin"))
    convo: list[dict[str, Any]] = [dict(m) for m in prep.messages]
    if convo and convo[0].get("role") == "system":
        convo[0] = {"role": "system", "content": f"{convo[0]['content']}\n\n{WORKSPACE_GM_TOOLS_ADDENDUM}"}

    tool_max_tokens = compute_tool_round_max_tokens(gm_profile, prep.estimated_prompt_tokens)
    extra_sources: list[WorkspaceGmSourceRef] = []
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    total_calls = 0

    for round_idx in range(MAX_WORKSPACE_GM_TOOL_ROUNDS):
        try:
            result = await active_llm.complete_with_tools(
                convo,
                tools,
                profile=gm_profile,
                max_tokens=tool_max_tokens,
                disable_reasoning=True,
            )
        except ToolsUnsupportedError:
            if round_idx == 0:
                raise
            logger.info(
                "Workspace GM tools rejected mid-loop for user '%s'; falling back to synthesis.",
                sanitize_log_value(user.id),
            )
            break
        except (RelayUnavailableError, RelayRemoteError):
            raise

        if not result.tool_calls:
            yield ("extra_sources", _dedupe_sources(extra_sources))
            yield ("final_text", strip_reasoning_blocks(result.content or ""))
            return

        convo.append(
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
            if total_calls >= MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN:
                convo.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": json.dumps({"error": "Tool call budget reached; answer using retrieved data."}),
                    }
                )
                continue
            total_calls += 1
            label = _describe_tool_status(tc.name, tc.arguments)
            yield ("tool_status", {"tool_name": tc.name, "label": label, "phase": "running"})
            tool_out, tool_sources = execute_workspace_gm_tool(
                repo,
                user=user,
                eff=eff,
                app_settings=app_settings,
                call=tc,
                effective_dispatch_mode=effective_dispatch_mode,
                effective_disclosure_mode=effective_disclosure_mode,
            )
            extra_sources.extend(tool_sources)
            tool_trace.append((tc.name, dict(tc.arguments or {}), tool_out))
            convo.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": json.dumps(tool_out, ensure_ascii=False),
                }
            )
            yield ("tool_status", {"tool_name": tc.name, "label": label, "phase": "done"})

    yield ("extra_sources", _dedupe_sources(extra_sources))
    yield ("fallback_stream", _build_synthesis_messages(prep.messages, tool_trace))
