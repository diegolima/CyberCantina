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
from app.engine.gm_talk import _estimate_tokens, strip_reasoning_blocks
from app.engine.llm_client import ToolsUnsupportedError, llm_client
from app.engine.workspace_gm.asset_proposals import build_asset_proposal
from app.engine.workspace_gm.config_proposals import build_config_proposal
from app.engine.workspace_gm.config_registry import (
    list_visible_config_sections,
    list_writable_config_sections,
    read_config_section,
)
from app.engine.workspace_gm.context_builder import (
    _MAX_ASSET_CHARS,
    _MAX_MAP_ASSET_CHARS,
    WorkspaceGmPreparedContext,
    fence_untrusted_asset,
    serialize_character_detail,
    serialize_note_detail,
    serialize_persona_detail,
    serialize_world_overview,
)
from app.engine.workspace_gm.note_proposals import build_note_proposal
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalForbiddenError,
    ProposalNotFoundError,
    ProposalValidationError,
)
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.schemas.auth import UserProfile
from app.schemas.llm_tools import LlmToolCall, LlmToolDefinition
from app.schemas.workspace_gm import (
    MAX_PROPOSALS_PER_TURN,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.workspace_gm")

MAX_WORKSPACE_GM_TOOL_ROUNDS = 4
MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN = 6
_PROPOSAL_TOOL_NAMES: frozenset[str] = frozenset(
    {"propose_asset_changes", "propose_note_change", "propose_config_changes"}
)

WORKSPACE_GM_TOOLS_ADDENDUM = (
    "=== WORKSPACE TOOLS POLICY ===\n"
    "- Read tools: `list_workspace_assets`, `get_asset`, `get_config_section`, `lookup_game_rules`.\n"
    "- Proposal tools (staging review cards only; NEVER direct saves): `propose_asset_changes` (Worlds, Characters, Personas), "
    "`propose_note_change` (personal `user_notes`), and `propose_config_changes` (role-permitted Profile & Server settings).\n"
    "- Inspect `get_config_section` before calling `propose_config_changes` so you propose accurate current values, "
    "`available_providers` (`{provider_id, model}`), and valid bounds. Standard users can only edit `profile_preferences` and `user_model_settings`.\n"
    "- Never propose edits to blocklisted fields (`base_url`, `api_key`, `provider_credential_store`, `embedding_profile`, `db_path`, `media_dir`, user accounts/roles, `active_theme_id`, or `active_prompt_preset_id`).\n"
    "- Group related edits for one target into ONE proposal call (max 3 proposals per turn; 1 proposal per target). "
    "Never claim changes are saved until the user applies them."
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


def _build_proposal_tool_definitions(*, is_admin: bool) -> list[LlmToolDefinition]:
    writable_sections = [s.id for s in list_writable_config_sections(is_admin=is_admin)]
    return [
        LlmToolDefinition(
            name="propose_asset_changes",
            description=(
                "Stage a batched sparse-patch checklist proposal to edit a saved World, Character, or Persona. "
                "Does NOT save automatically—the user reviews checkboxes and may edit values before applying."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["world", "character", "persona"]},
                    "id_or_name": {"type": "string", "description": "Exact ID or name of the owned asset."},
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the proposed edits."},
                    "patches": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "description": "Allowed field path (e.g. 'global_rules.tone', 'location.description', 'lore_nodes', 'core_persona', 'equipped')."},
                                "op": {"type": "string", "enum": ["set", "add_item", "update_item", "remove_item"]},
                                "value": {"description": "Replacement value or item/lore object (omit for remove_item)."},
                                "target_id": {"type": "string", "description": "Item, shard, voice anchor ('va_0'), location, container (depth=1), or lore ID."},
                                "parent_id": {"type": "string", "description": "Parent location or depth=1 container ID for scoped lore_nodes."},
                                "rationale": {"type": "string", "description": "Short reason why this edit helps."},
                            },
                            "required": ["field", "op", "rationale"],
                        },
                    },
                },
                "required": ["kind", "id_or_name", "summary", "patches"],
            },
        ),
        LlmToolDefinition(
            name="propose_note_change",
            description=(
                "Stage a proposal to create or update a personal scratchpad note (`user_notes`). "
                "Rejected for read-only character notes (`char_note_*`). Requires explicit user approval."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["create", "update"]},
                    "note_id_or_title": {"type": "string", "description": "Existing note ID or exact title (required for mode='update')."},
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the note change."},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "is_starred": {"type": "boolean"},
                },
                "required": ["mode", "summary"],
            },
        ),
        LlmToolDefinition(
            name="propose_config_changes",
            description=(
                "Stage a batched configuration change checklist for a role-permitted Profile or Server settings section. "
                "Does NOT save automatically. Inspect get_config_section first for current values and available_providers. "
                "Model selection uses field='<role>.provider_model' with value={'provider_id': ..., 'model': ...}."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": writable_sections,
                        "description": "Target writable configuration section ID.",
                    },
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the proposed configuration updates."},
                    "patches": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "description": "Writable field path inside the section (e.g. 'gm_tools_enabled', 'actor_profile.provider_model', 'actor_profile.temperature', 'model_routing.rules')."},
                                "op": {"type": "string", "enum": ["set", "add_item", "update_item", "remove_item"]},
                                "value": {"description": "Replacement scalar, null (for nullable fields), {'provider_id', 'model'}, or routing rule object."},
                                "target_id": {"type": "string", "description": "Existing routing rule ID for model_routing.rules update_item/remove_item."},
                                "rationale": {"type": "string", "description": "Short explanation of why this setting change helps."},
                            },
                            "required": ["field", "op", "rationale"],
                        },
                    },
                },
                "required": ["section", "summary", "patches"],
            },
        ),
    ]


def build_workspace_gm_tool_definitions(*, is_admin: bool) -> list[LlmToolDefinition]:
    """Build the 7-tool Workspace Neuromancer catalog scoped to the caller's role."""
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
        *_build_proposal_tool_definitions(is_admin=is_admin),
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
    if name == "propose_asset_changes":
        target = str(payload.get("id_or_name") or payload.get("kind") or "asset")
        return f"Drafting proposal for {target[:36]}…"
    if name == "propose_note_change":
        mode = str(payload.get("mode") or "update")
        target = str(payload.get("note_id_or_title") or payload.get("title") or "note")
        return f"Drafting note {mode} for {target[:32]}…"
    if name == "propose_config_changes":
        sec = str(payload.get("section") or "settings")
        return f"Drafting config proposal for {sec}…"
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


def _coerce_int_limit(raw: Any, default: int, lo: int, hi: int) -> int:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(val, hi))


def _exec_list_assets(
    repo: CantinaRepository,
    user: UserProfile,
    args: dict[str, Any],
) -> dict[str, Any]:
    kind = args.get("kind")
    q_cf = str(args.get("query") or "").strip().casefold()
    limit = _coerce_int_limit(args.get("limit"), 12, 1, 25)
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
        max_chars = _MAX_MAP_ASSET_CHARS if section == "map" else _MAX_ASSET_CHARS
        return (
            {"fenced_asset": fence_untrusted_asset("world", full.name, data, max_chars=max_chars)},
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


def _exec_proposal_tool(
    repo: CantinaRepository,
    user: UserProfile,
    call: LlmToolCall,
    *,
    eff: Any = None,
    app_settings: AppSettings | None = None,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
) -> tuple[dict[str, Any], list[WorkspaceGmSourceRef], WorkspaceGmProposal | None]:
    args = call.arguments or {}
    try:
        if call.name == "propose_asset_changes":
            raw_patches = args.get("patches")
            if not isinstance(raw_patches, list):
                return {"error": "'patches' must be a JSON array of patch objects."}, [], None
            proposal, src = build_asset_proposal(
                repo,
                user,
                kind=str(args.get("kind") or ""),
                id_or_name=str(args.get("id_or_name") or ""),
                summary=str(args.get("summary") or ""),
                patches=raw_patches,
            )
            sources = [src]
        elif call.name == "propose_config_changes":
            raw_patches = args.get("patches")
            if not isinstance(raw_patches, list):
                return {"error": "'patches' must be a JSON array of patch objects."}, [], None
            if app_settings is None:
                return {"error": "Server settings context is unavailable."}, [], None
            proposal, src = build_config_proposal(
                repo,
                user,
                section_id=str(args.get("section") or ""),
                summary=str(args.get("summary") or ""),
                patches=raw_patches,
                eff=eff,
                app_settings=app_settings,
                effective_dispatch_mode=effective_dispatch_mode,
                effective_disclosure_mode=effective_disclosure_mode,
            )
            sources = [src]
        else:
            raw_tags = args.get("tags")
            clean_tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else None
            proposal, sources = build_note_proposal(
                repo,
                user,
                mode=str(args.get("mode") or ""),
                note_id_or_title=str(args["note_id_or_title"]) if args.get("note_id_or_title") is not None else None,
                summary=str(args.get("summary") or ""),
                title=str(args["title"]) if args.get("title") is not None else None,
                content=str(args["content"]) if args.get("content") is not None else None,
                tags=clean_tags,
                is_starred=bool(args["is_starred"]) if args.get("is_starred") is not None else None,
            )
    except (
        ProposalValidationError,
        ProposalNotFoundError,
        ProposalConflictError,
        ProposalForbiddenError,
    ) as exc:
        return {"error": exc.user_message}, [], None

    return (
        {
            "status": "proposal_staged",
            "proposal_id": proposal.proposal_id,
            "target_kind": proposal.target_kind,
            "target_id": proposal.target_id,
            "target_label": proposal.target_label,
            "will_fork_cow": proposal.will_fork_cow,
            "campaigns_using": proposal.campaigns_using,
            "change_count": len(proposal.changes),
            "note": (
                "Staged for explicit user approval in the checklist UI; NOT saved yet. "
                "Do not call this proposal tool again for this target in this turn."
            ),
        },
        sources,
        proposal,
    )


def execute_workspace_gm_tool_with_proposal(
    repo: CantinaRepository,
    *,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    call: LlmToolCall,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
) -> tuple[dict[str, Any], list[WorkspaceGmSourceRef], WorkspaceGmProposal | None]:
    """Execute any Workspace Neuromancer tool and return `(output, sources, staged_proposal)`."""
    if call.name in _PROPOSAL_TOOL_NAMES:
        return _exec_proposal_tool(
            repo,
            user,
            call,
            eff=eff,
            app_settings=app_settings,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
    out, srcs = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=app_settings,
        call=call,
        effective_dispatch_mode=effective_dispatch_mode,
        effective_disclosure_mode=effective_disclosure_mode,
    )
    return out, srcs, None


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
    if call.name in _PROPOSAL_TOOL_NAMES:
        out, srcs, _prop = _exec_proposal_tool(
            repo,
            user,
            call,
            eff=eff,
            app_settings=app_settings,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
        return out, srcs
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
        limit = _coerce_int_limit(args.get("limit"), 2, 1, 3)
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

    extra_sources: list[WorkspaceGmSourceRef] = []
    tool_trace: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    staged_proposals: list[WorkspaceGmProposal] = []
    seen_proposal_targets: set[tuple[str, str]] = set()
    total_calls = 0

    for round_idx in range(MAX_WORKSPACE_GM_TOOL_ROUNDS):
        est_convo_tokens = sum(
            _estimate_tokens(json.dumps(m, ensure_ascii=False)) for m in convo
        )
        tool_max_tokens = compute_tool_round_max_tokens(gm_profile, est_convo_tokens)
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
            if (
                tc.name in _PROPOSAL_TOOL_NAMES
                and not tc.arguments
                and (result.done_reason or "").lower() == "length"
            ):
                tool_out = {
                    "error": (
                        "Tool call arguments were truncated at the output token limit; "
                        "propose fewer edits per batch or keep descriptions slightly more concise."
                    )
                }
                tool_sources = []
                staged_prop = None
            elif tc.name in _PROPOSAL_TOOL_NAMES and len(staged_proposals) >= MAX_PROPOSALS_PER_TURN:
                tool_out: dict[str, Any] = {
                    "error": f"Proposal limit reached (max {MAX_PROPOSALS_PER_TURN} proposals per turn)."
                }
                tool_sources: list[WorkspaceGmSourceRef] = []
                staged_prop = None
            else:
                tool_out, tool_sources, staged_prop = execute_workspace_gm_tool_with_proposal(
                    repo,
                    user=user,
                    eff=eff,
                    app_settings=app_settings,
                    call=tc,
                    effective_dispatch_mode=effective_dispatch_mode,
                    effective_disclosure_mode=effective_disclosure_mode,
                )
            if staged_prop is not None:
                dedup_id = staged_prop.target_id or f"__create_{staged_prop.target_label.casefold()}"
                target_key = (staged_prop.target_kind, dedup_id)
                if target_key in seen_proposal_targets:
                    tool_out = {
                        "error": (
                            f"A proposal for {staged_prop.target_kind} '{staged_prop.target_label}' "
                            "was already staged in this turn."
                        )
                    }
                    tool_sources = []
                else:
                    seen_proposal_targets.add(target_key)
                    staged_proposals.append(staged_prop)
                    yield ("proposal", staged_prop.model_dump())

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
