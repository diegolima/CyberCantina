"""Spoiler-gated read-only campaign tools, World Codex proposal tool, and bounded GM tool loop."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.config import ModelProfile
from app.db.repos.base import utc_now_iso
from app.db.repos.turns import resolve_effective_location_props
from app.db.repository import CantinaRepository
from app.engine.game_mechanics import (
    format_mechanics_tool_result,
    get_subcategory_map,
    load_mechanics_catalog,
    search_mechanics_articles,
)
from app.engine.gm_codex import find_world_codex_duplicates
from app.engine.gm_talk import (
    GmPreparedContext,
    _BranchVisibility,
    _collapse_inline,
    _compute_branch_visibility,
    _container_breadcrumb,
    _format_character_detail,
    _format_turn_prose_snippet,
    _is_lore_visible,
    _visible_location_exits_for_gm,
    strip_reasoning_blocks,
)
from app.engine.llm_client import ToolsUnsupportedError, llm_client
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    evaluate_routine_schedule_state,
    is_world_clock_parseable,
    mask_movement_plan_for_player,
)
from app.engine.parties import default_party_name, find_member_party
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.schemas.gm import (
    GmCodexProposal,
    GmMovementPlanAction,
    GmMovementPlanProposalDraft,
    GmMovementProposal,
    GmSourceRef,
    GmWorldLoreDraftLLMOutput,
)
from app.schemas.llm_tools import LlmToolCall, LlmToolDefinition
from app.schemas.party import (
    DEFAULT_DWELL_MINUTES,
    MAX_DWELL_MINUTES,
    MAX_UNIT_SPEED_MODIFIER,
    MIN_UNIT_SPEED_MODIFIER,
    MovementPlan,
    MovementPlanMode,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    format_routine_hhmm,
    parse_routine_hhmm,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import (
    WORLD_LORE_CATEGORIES,
    LocationEdge,
    LocationNode,
    WorldLoreNodeDraft,
    resolve_revealed_edge_pairs,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.gm_tools")

MAX_GM_TOOL_ROUNDS = 4
MAX_GM_TOOL_CALLS_PER_TURN = 6
MAX_GM_PROPOSALS_PER_TURN = 3

GM_TOOLS_SYSTEM_ADDENDUM = (
    "=== AGENTIC TOOLS POLICY ===\n"
    "- You have read-only lookup tools (`search_world_codex`, `get_world_codex_entry`, `search_campaign_turns`, "
    "`get_campaign_turns`, `get_campaign_entity`, `get_movement_plans`) to inspect earlier turns, Codex entries, off-screen routes/routines, or entities not shown in recent context.\n"
    "- You also have `propose_world_lore_entry` and `propose_movement_plan`, which present editable confirmation cards to the player (neither saves automatically).\n"
    "- Call `search_world_codex` before proposing a new Codex entry so you avoid duplicates; call `get_movement_plans` before proposing a movement/routine change so you see valid location IDs and current plans.\n"
    "- ONLY call `propose_world_lore_entry` when the player explicitly asks to add, save, create, draft, or update a World Codex entry. "
    "ONLY call `propose_movement_plan` when the player explicitly asks to create, set, adjust, or clear an NPC or party route/routine. "
    "Do NOT call either proposal tool for purely exploratory questions.\n"
    "- Never write OOC turn numbers inside `content` (use `source_turns` instead). After calling a proposal tool, "
    "tell the player the draft card is ready for review and confirmation—never claim it is already saved."
)

GM_TOOLS_MECHANICS_ADDENDUM = (
    "- You ALSO have `lookup_game_rules(query)` for CyberCantina application and simulation mechanics "
    "(CARE emotions/bonds/half-lives, d20 modes & tiers, `/choice`, whispers/privacy, parties, map links & travel math, "
    "3-tier memory & Context Health, timelines/bookmarks, GM Mode & Neuromancer).\n"
    "- Use `lookup_game_rules` ONLY for CyberCantina game/engine rules—NEVER for in-world story canon or faction rules, "
    "and NEVER pass game mechanics into `propose_world_lore_entry`."
)

GM_MECHANICS_TOOL_DEFINITION = LlmToolDefinition(
    name="lookup_game_rules",
    description=(
        "Look up CyberCantina app and simulation rules (CARE emotions/bonds/half-lives, d20 modes & outcome tiers, "
        "/choice, whispers & privacy, parties, map links & travel math, 3-tier memory & Context Health, "
        "timelines/bookmarks, GM Mode & Neuromancer). Do NOT use for in-world story lore or faction rules. "
        "Returns matched article summaries, scales, and Under the Hood constants in one call."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Game mechanic topic, command, or keyword (e.g., 'composure half-life', 'd20 critical failure', '/choice gates', 'travel speed modifier').",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 3,
                "default": 2,
                "description": "Maximum number of matched mechanic articles to return (1-3).",
            },
        },
        "required": ["query"],
    },
)

GM_TOOL_DEFINITIONS: list[LlmToolDefinition] = [
    LlmToolDefinition(
        name="search_world_codex",
        description=(
            "Search active-branch World Codex entries by keyword, tag, or category. "
            "Use this to check existing canon and avoid duplicate Codex proposals."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords, entity name, or topic to search."},
                "category": {
                    "type": "string",
                    "enum": list(WORLD_LORE_CATEGORIES),
                    "description": "Optional World Codex category filter.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 12, "default": 8},
            },
            "required": ["query"],
        },
    ),
    LlmToolDefinition(
        name="get_world_codex_entry",
        description="Read the full text and tags of a single World Codex entry by ID or title.",
        parameters={
            "type": "object",
            "properties": {
                "lore_id": {"type": "string", "description": "Exact LoreNode ID if known."},
                "title": {"type": "string", "description": "Exact or partial World Codex entry title."},
            },
        },
    ),
    LlmToolDefinition(
        name="search_campaign_turns",
        description=(
            "Search earlier turns along the active timeline branch by keywords. "
            "Useful when looking up past encounters or details older than working memory."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords or names to find in past turns."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 8, "default": 5},
            },
            "required": ["query"],
        },
    ),
    LlmToolDefinition(
        name="get_campaign_turns",
        description="Read verbatim active-branch turn records across an inclusive turn-number range (max 6 turns per call).",
        parameters={
            "type": "object",
            "properties": {
                "start_turn": {"type": "integer", "minimum": 0, "description": "Starting branch turn number."},
                "end_turn": {"type": "integer", "minimum": 0, "description": "Ending branch turn number (inclusive)."},
            },
            "required": ["start_turn", "end_turn"],
        },
    ),
    LlmToolDefinition(
        name="get_campaign_entity",
        description="Look up permitted details of a campaign character, player persona, visited location, or visited container.",
        parameters={
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["character", "persona", "location", "container"],
                    "description": "Entity kind to inspect.",
                },
                "query": {"type": "string", "description": "Entity name or ID."},
            },
            "required": ["kind", "query"],
        },
    ),
    LlmToolDefinition(
        name="propose_world_lore_entry",
        description=(
            "Present a tentative World Codex entry card for the player to edit, confirm, or cancel. "
            "Call ONLY on explicit player request to add/save/create/draft/update a Codex entry."
        ),
        parameters={
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": list(WORLD_LORE_CATEGORIES),
                    "description": "World Codex category (enemies/hazards -> 'threat', notable NPCs -> 'figure', devices/items -> 'artifact').",
                },
                "title": {"type": "string", "description": "Concise in-universe Codex title (<= 120 chars)."},
                "entity_tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "3 to 8 concise retrieval keywords.",
                },
                "content": {
                    "type": "string",
                    "description": "Concise in-universe encyclopedia prose (<= 2000 chars). Do NOT include OOC turn citations.",
                },
                "source_turns": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Optional supporting turn numbers for UI provenance only.",
                },
                "replace_lore_id": {
                    "type": "string",
                    "description": "Optional existing World Codex entry ID when updating an existing entry.",
                },
            },
            "required": ["category", "title", "entity_tags", "content"],
        },
    ),
    LlmToolDefinition(
        name="get_movement_plans",
        description=(
            "Inspect active NPC-party and solo-character movement plans, live Mode 2 schedule status/lateness, "
            "clock parseability, and permitted routable locations on the current branch."
        ),
        parameters={
            "type": "object",
            "properties": {
                "unit_query": {
                    "type": "string",
                    "description": "Optional character or NPC party name/ID filter.",
                },
                "include_routable_locations": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include allowed routable location IDs and names.",
                },
            },
            "required": [],
        },
    ),
    LlmToolDefinition(
        name="propose_movement_plan",
        description=(
            "Present a tentative confirmation card to set, update, or clear a Mode 1 ('manual') route or "
            "Mode 2 ('routine') daily clock schedule for a solo NPC or NPC party. Never mutates campaign state until confirmed."
        ),
        parameters={
            "type": "object",
            "properties": {
                "unit_kind": {
                    "type": "string",
                    "enum": ["party", "character"],
                    "description": "Target unit type ('party' for an NPC-only group, 'character' for a solo NPC).",
                },
                "unit_id_or_name": {
                    "type": "string",
                    "description": "Exact ID or name of the NPC party or solo character.",
                },
                "action": {
                    "type": "string",
                    "enum": ["set", "clear"],
                    "default": "set",
                    "description": "'set' to create/replace a route or routine; 'clear' to remove it.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["routine", "manual"],
                    "default": "routine",
                    "description": "'routine' (Mode 2 HH:MM daily schedule) or 'manual' (Mode 1 waypoints).",
                },
                "routine_entries": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "target_time": {"type": "string", "description": "HH:MM 24-hour time."},
                            "location_id": {"type": "string", "description": "Permitted destination location ID."},
                            "label": {"type": "string", "description": "Optional short activity label."},
                        },
                        "required": ["target_time", "location_id"],
                    },
                    "description": "Chronological stops when action == 'set' and mode == 'routine'.",
                },
                "target_location_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered waypoint location IDs when action == 'set' and mode == 'manual'.",
                },
                "loop": {"type": "boolean", "default": False},
                "dwell_minutes": {"type": "integer", "minimum": 0, "maximum": 10080, "default": 0},
                "unit_speed_modifier": {"type": "number", "minimum": 0.25, "maximum": 10.0, "default": 1.0},
                "rationale": {"type": "string", "description": "Concise 1-sentence note explaining this route proposal."},
            },
            "required": ["unit_kind", "unit_id_or_name", "action"],
        },
    ),
]


def describe_gm_tool_status(tool_name: str, args: dict[str, Any] | None = None) -> str:
    """Return a concise, human-readable status label for SSE `tool_status` events."""
    a = args or {}
    if tool_name == "search_world_codex":
        return "Searching World Codex…"
    if tool_name == "get_world_codex_entry":
        return "Reading Codex entry…"
    if tool_name == "search_campaign_turns":
        return "Searching campaign turns…"
    if tool_name == "get_campaign_turns":
        try:
            lo = int(a.get("start_turn", 0))
            hi = int(a.get("end_turn", lo))
            if hi < lo:
                lo, hi = hi, lo
            return f"Checking Turn {lo}…" if lo == hi else f"Checking Turns {lo}–{hi}…"
        except (TypeError, ValueError):
            return "Checking campaign turns…"
    if tool_name == "get_campaign_entity":
        return "Inspecting campaign records…"
    if tool_name == "propose_world_lore_entry":
        return "Preparing World Codex proposal…"
    if tool_name == "get_movement_plans":
        return "Inspecting movement routes & routines…"
    if tool_name == "propose_movement_plan":
        return "Preparing movement plan proposal…"
    if tool_name == "lookup_game_rules":
        return "Checking CyberCantina game rules…"
    return "Running GM lookup…"


def _load_unmasked_world_and_leaf(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
) -> tuple[list[LocationNode], list[LocationEdge], str, Any, dict[str, Any], set[str]]:
    """Load full active-branch world & unmasked leaf snapshot so GM tools never inspect pre-masked state."""
    try:
        world_rec = repo.get_world(
            bundle.campaign.world_id,
            owner_id=bundle.campaign.owner_id,
            valid_turn_ids=vis.valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locations = list(world_rec.locations)
        world_edges = list(world_rec.edges)
    except Exception:
        full_locations = list(bundle.visible_locations)
        world_edges = list(bundle.visible_edges)

    raw_leaf = None
    leaf_id = bundle.campaign.active_leaf_turn_id
    if leaf_id:
        try:
            raw_leaf = repo.get_turn_node(leaf_id)
        except Exception:
            raw_leaf = None

    raw_snap = raw_leaf.world_snapshot if raw_leaf is not None else bundle.current_world_snapshot
    raw_states = (
        raw_leaf.character_states
        if raw_leaf is not None and raw_leaf.character_states
        else bundle.character_states
    )
    anchor_loc_id = raw_snap.active_location_id or bundle.active_location.id
    if vis.unlock_lore:
        reachable_ids = {loc.id for loc in full_locations}
    else:
        rev_ids = set(raw_snap.revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
        start_id = next(
            (loc.id for loc in full_locations if loc.is_starting_location),
            full_locations[0].id if full_locations else anchor_loc_id,
        )
        reachable_ids = compute_non_secret_reachable_location_ids(
            full_locations,
            world_edges,
            start_location_id=start_id,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            visited_location_ids=raw_snap.visited_location_ids or (),
            current_location_id=anchor_loc_id,
        )
    return full_locations, world_edges, anchor_loc_id, raw_snap, dict(raw_states), reachable_ids


def _plan_has_secret_stops(
    plan: MovementPlan | None,
    *,
    non_secret_reachable_ids: set[str],
) -> bool:
    if plan is None:
        return False
    for entry in plan.routine_entries:
        if entry.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or entry.location_id not in non_secret_reachable_ids:
            return True
    for tid in plan.target_location_ids:
        if tid not in non_secret_reachable_ids:
            return True
    for ov in plan.known_secret_links:
        if (
            ov.from_location_id not in non_secret_reachable_ids
            or ov.to_location_id not in non_secret_reachable_ids
        ):
            return True
    return False


def mask_gm_movement_proposals_for_player(
    proposals: list[GmMovementProposal],
    *,
    unlock_lore: bool,
    edges: list[LocationEdge],
    revealed_edge_ids: set[str],
    revealed_edge_pairs: set[tuple[str, str]],
    non_secret_reachable_ids: set[str],
) -> list[GmMovementProposal]:
    """Redact secret stops & rationale in persisted GmMovementProposal cards when GM Mode is OFF."""
    _unused = (edges, revealed_edge_ids, revealed_edge_pairs)
    if unlock_lore or not proposals:
        return list(proposals)
    masked_list: list[GmMovementProposal] = []
    for prop in proposals:
        d = prop.draft
        has_secret_entry = any(
            e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or e.location_id not in non_secret_reachable_ids
            for e in d.routine_entries
        )
        has_secret_target = any(
            tid == SECRET_ROUTINE_LOCATION_SENTINEL
            or tid not in non_secret_reachable_ids
            for tid in d.target_location_ids
        )
        has_secret = bool(
            prop.has_hidden_secret_stops or has_secret_entry or has_secret_target
        )
        if not has_secret:
            masked_list.append(prop)
            continue
        if d.action == "clear":
            masked_draft = d.model_copy(
                update={
                    "routine_entries": [],
                    "target_location_ids": [],
                    "rationale": "",
                }
            )
        elif d.mode == "routine":
            masked_entries = [
                e.model_copy(
                    update={
                        "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                        "label": None,
                    }
                )
                if (
                    e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
                    or e.location_id not in non_secret_reachable_ids
                )
                else e
                for e in d.routine_entries
            ]
            masked_draft = d.model_copy(
                update={
                    "routine_entries": masked_entries,
                    "target_location_ids": [],
                    "rationale": "",
                }
            )
        else:
            filtered_targets = [
                tid
                for tid in d.target_location_ids
                if tid != SECRET_ROUTINE_LOCATION_SENTINEL
                and tid in non_secret_reachable_ids
            ]
            masked_draft = d.model_copy(
                update={
                    "routine_entries": [],
                    "target_location_ids": filtered_targets,
                    "rationale": "",
                }
            )
        masked_list.append(
            prop.model_copy(
                update={
                    "draft": masked_draft,
                    "has_hidden_secret_stops": True,
                }
            )
        )
    return masked_list


def _is_base_world_node(lore_id: str, campaign_id: str | None, origin_lore_id: str | None, base_ids: set[str]) -> bool:
    return (
        campaign_id is None
        or lore_id in base_ids
        or (origin_lore_id is not None and origin_lore_id in base_ids)
    )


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
    sources: list[GmSourceRef] = []
    visible_world_nodes = [
        ln for ln in bundle.world_lore_nodes if _is_lore_visible(ln, vis)
    ]

    if name == "search_world_codex":
        query = str(args.get("query") or "").strip()
        cat_filter = str(args.get("category") or "").strip().lower() or None
        try:
            limit = max(1, min(12, int(args.get("limit") or 8)))
        except (TypeError, ValueError):
            limit = 8

        q_tokens = [tok for tok in query.lower().split() if len(tok) >= 2]
        world_nodes_by_id = {ln.id: ln for ln in visible_world_nodes}
        scored: dict[str, tuple[int, Any]] = {}

        for ln in visible_world_nodes:
            if cat_filter and ln.category != cat_filter:
                continue
            title_low = ln.title.lower()
            tags_low = " ".join(ln.entity_tags).lower()
            content_low = ln.content.lower()
            score = 0
            if query and query.lower() in title_low:
                score += 10
            for tok in q_tokens:
                if tok in title_low:
                    score += 4
                if tok in tags_low:
                    score += 3
                if tok in content_low:
                    score += 1
            if not query or score > 0:
                scored[ln.id] = (score, ln)

        if query:
            try:
                vec_hits = await repo.vector_store.search_memories(
                    queries=[query],
                    mentioned_entities=q_tokens[:5],
                    world_id=bundle.campaign.world_id,
                    character_id="__gm_talk__",
                    campaign_id=bundle.campaign.id,
                    valid_branch_turn_ids=vis.valid_turn_ids,
                    top_k=limit,
                )
                for hit in vec_hits:
                    if hit.source_type != "lore" or hit.id not in world_nodes_by_id:
                        continue
                    ln = world_nodes_by_id[hit.id]
                    if cat_filter and ln.category != cat_filter:
                        continue
                    prev_score = scored.get(ln.id, (0, ln))[0]
                    scored[ln.id] = (prev_score + 5, ln)
            except Exception:
                pass

        ranked = sorted(scored.values(), key=lambda item: (-item[0], item[1].title.lower()))[:limit]
        results = []
        for _, ln in ranked:
            is_base = _is_base_world_node(ln.id, ln.campaign_id, ln.origin_lore_id, base_world_ids)
            results.append(
                {
                    "id": ln.id,
                    "title": ln.title,
                    "category": ln.category,
                    "entity_tags": list(ln.entity_tags),
                    "snippet": _collapse_inline(ln.content, 220),
                    "is_base_world": is_base,
                }
            )
            sources.append(GmSourceRef(kind="lore", id=ln.id, label=ln.title))
        return {"entries": results, "total_world_codex": len(visible_world_nodes)}, sources, None

    if name == "get_world_codex_entry":
        lore_id = str(args.get("lore_id") or "").strip()
        title = str(args.get("title") or "").strip()
        target = None
        if lore_id:
            target = next((ln for ln in visible_world_nodes if ln.id == lore_id), None)
        if target is None and title:
            title_low = title.lower()
            target = next((ln for ln in visible_world_nodes if ln.title.lower() == title_low), None)
            if target is None:
                target = next((ln for ln in visible_world_nodes if title_low in ln.title.lower()), None)
        if target is None:
            return {"error": "World Codex entry not found."}, sources, None
        sources.append(GmSourceRef(kind="lore", id=target.id, label=target.title))
        return (
            {
                "id": target.id,
                "title": target.title,
                "category": target.category,
                "entity_tags": list(target.entity_tags),
                "content": target.content,
                "is_base_world": _is_base_world_node(
                    target.id, target.campaign_id, target.origin_lore_id, base_world_ids
                ),
            },
            sources,
            None,
        )

    if name == "search_campaign_turns":
        query = str(args.get("query") or "").strip()
        try:
            limit = max(1, min(8, int(args.get("limit") or 5)))
        except (TypeError, ValueError):
            limit = 5
        q_tokens = [tok for tok in query.lower().split() if len(tok) >= 2]
        matches: list[tuple[int, Any]] = []
        for turn in bundle.active_branch_turns:
            parts = [turn.user_message or "", turn.raw_prose or "", turn.user_note or ""]
            if vis.unlock_lore:
                if turn.cognitions:
                    parts.extend(f"{c.want} {c.feeling} {c.recall}" for c in turn.cognitions.values())
                elif turn.cognition:
                    parts.append(f"{turn.cognition.want} {turn.cognition.feeling} {turn.cognition.recall}")
            hay = " ".join(parts).lower()
            score = sum(1 for tok in q_tokens if tok in hay)
            if query and query.lower() in hay:
                score += 4
            if not query or score > 0:
                matches.append((score, turn))
        matches.sort(key=lambda item: (-item[0], -item[1].depth_index))
        turns_out = []
        for _, turn in matches[:limit]:
            loc_obj = vis.loc_by_id.get(turn.world_snapshot.active_location_id)
            loc_name = loc_obj.name if loc_obj else turn.world_snapshot.active_location_id
            turns_out.append(
                {
                    "turn_number": turn.depth_index,
                    "turn_id": turn.id,
                    "timestamp": turn.world_snapshot.world_timestamp,
                    "location": loc_name,
                    "snippet": _format_turn_prose_snippet(turn, include_cognition=vis.unlock_lore, max_chars=550),
                }
            )
            sources.append(GmSourceRef(kind="turn", id=turn.id, label=f"Turn {turn.depth_index}"))
        return {"turns": turns_out}, sources, None

    if name == "get_campaign_turns":
        try:
            start_t = int(args.get("start_turn", 0))
            end_t = int(args.get("end_turn", start_t))
        except (TypeError, ValueError):
            return {"error": "Invalid turn range."}, sources, None
        if end_t < start_t:
            start_t, end_t = end_t, start_t
        if end_t - start_t > 5:
            end_t = start_t + 5
        turns_out = []
        for turn in bundle.active_branch_turns:
            if start_t <= turn.depth_index <= end_t:
                turns_out.append(
                    {
                        "turn_number": turn.depth_index,
                        "turn_id": turn.id,
                        "detail": _format_turn_prose_snippet(
                            turn, include_cognition=vis.unlock_lore, max_chars=1400
                        ),
                    }
                )
                sources.append(GmSourceRef(kind="turn", id=turn.id, label=f"Turn {turn.depth_index}"))
        return {"turns": turns_out}, sources, None

    if name == "get_campaign_entity":
        kind = str(args.get("kind") or "").strip().lower()
        query = str(args.get("query") or "").strip().lower()
        if not query:
            return {"error": "Entity query is required."}, sources, None

        if kind == "persona":
            persona = bundle.campaign.persona_snapshot
            player_turn_state = bundle.current_persona_turn_state
            if persona and (query in persona.name.lower() or query == persona.id.lower() or query in ("player", "you")):
                sources.append(GmSourceRef(kind="persona", id=persona.id, label=persona.name))
                eq_list = player_turn_state.equipped if player_turn_state is not None else persona.equipped
                inv_list = player_turn_state.inventory if player_turn_state is not None else persona.inventory
                return (
                    {
                        "kind": "persona",
                        "id": persona.id,
                        "name": persona.name,
                        "tagline": persona.tagline,
                        "bio": persona.persona_bio,
                        "equipped": [it.name for it in eq_list],
                        "inventory": [it.name for it in inv_list],
                        "physical_stance": (
                            player_turn_state.physical_stance
                            if player_turn_state is not None
                            else "unspecified"
                        ),
                        "physical_context": (
                            player_turn_state.physical_context
                            if player_turn_state is not None
                            else ""
                        ),
                    },
                    sources,
                    None,
                )
            if persona is None and query in ("player", "you"):
                return (
                    {
                        "kind": "persona",
                        "id": "user",
                        "name": "Player",
                        "tagline": "",
                        "bio": "",
                        "equipped": [it.name for it in (player_turn_state.equipped if player_turn_state else [])],
                        "inventory": [it.name for it in (player_turn_state.inventory if player_turn_state else [])],
                        "physical_stance": (
                            player_turn_state.physical_stance
                            if player_turn_state is not None
                            else "unspecified"
                        ),
                        "physical_context": (
                            player_turn_state.physical_context
                            if player_turn_state is not None
                            else ""
                        ),
                    },
                    sources,
                    None,
                )
            return {"error": "Persona not found."}, sources, None

        if kind == "character":
            matches = [
                c
                for c in bundle.character_records.values()
                if query == c.id.lower() or query in c.name.lower()
            ]
            if not matches:
                return {"error": "Character not found."}, sources, None
            char = matches[0]
            state = bundle.character_states.get(char.id)
            serialized_movement_plan: dict[str, Any] | None = None
            if state is not None and state.movement_plan is not None:
                if vis.unlock_lore:
                    serialized_movement_plan = state.movement_plan.model_dump()
                else:
                    try:
                        world_edges = repo.get_world(
                            bundle.campaign.world_id,
                            owner_id=bundle.campaign.owner_id,
                            valid_turn_ids={t.id for t in bundle.active_branch_turns},
                            campaign_id=bundle.campaign.id,
                        ).edges
                    except Exception:
                        world_edges = bundle.visible_edges
                    masked_mp = mask_movement_plan_for_player(
                        state.movement_plan,
                        edges=world_edges,
                        revealed_edge_ids=vis.revealed_edge_ids,
                        revealed_edge_pairs=vis.revealed_edge_pairs,
                        non_secret_reachable_ids=vis.non_secret_reachable_ids,
                    )
                    serialized_movement_plan = (
                        masked_mp.model_dump() if masked_mp is not None else None
                    )
            sources.append(GmSourceRef(kind="character", id=char.id, label=char.name))
            return (
                {
                    "kind": "character",
                    "id": char.id,
                    "name": char.name,
                    "physical_stance": state.physical_stance if state is not None else "unspecified",
                    "physical_context": state.physical_context if state is not None else "",
                    "arc_objective": (
                        state.arc_objective.model_dump()
                        if state is not None and state.arc_objective is not None
                        else None
                    ),
                    "movement_plan": serialized_movement_plan,
                    "summary": _format_character_detail(char, state, vis=vis, detailed=True),
                },
                sources,
                None,
            )

        if kind == "location":
            for loc in vis.loc_by_id.values():
                if not vis.unlock_lore and loc.id not in vis.visited_location_ids:
                    continue
                if query == loc.id.lower() or query in loc.name.lower():
                    sources.append(GmSourceRef(kind="location", id=loc.id, label=loc.name))
                    permitted_lore = [
                        {"title": ln.title, "category": ln.category, "content": ln.content}
                        for ln in loc.lore_nodes
                        if _is_lore_visible(ln, vis, owner_location_id=loc.id)
                    ]
                    permitted_props = [
                        {
                            "id": p.id,
                            "name": p.name,
                            "note": p.note,
                            "is_hidden": p.is_hidden,
                            "auto_spawned": p.auto_spawned,
                        }
                        for p in resolve_effective_location_props(
                            loc,
                            vis.bundle.current_world_snapshot,
                            include_hidden=vis.unlock_lore,
                        )
                    ]
                    return (
                        {
                            "kind": "location",
                            "id": loc.id,
                            "name": loc.name,
                            "summary": loc.summary,
                            "description": loc.description,
                            "environmental_tags": list(loc.environmental_tags),
                            "connections": _visible_location_exits_for_gm(loc.id, vis),
                            "local_lore": permitted_lore,
                            "props": permitted_props,
                        },
                        sources,
                        None,
                    )
            return {"error": "Location not found or not yet visited."}, sources, None

        if kind == "container":
            for cont in vis.cont_by_id.values():
                if not vis.unlock_lore and cont.id not in vis.visited_container_ids:
                    continue
                if query == cont.id.lower() or query in cont.name.lower():
                    sources.append(GmSourceRef(kind="container", id=cont.id, label=cont.name))
                    permitted_lore = [
                        {"title": ln.title, "category": ln.category, "content": ln.content}
                        for ln in cont.lore_nodes
                        if _is_lore_visible(ln, vis, owner_container_id=cont.id)
                    ]
                    return (
                        {
                            "kind": "container",
                            "id": cont.id,
                            "name": cont.name,
                            "breadcrumb": _container_breadcrumb(cont.id, vis.cont_by_id),
                            "depth": cont.depth,
                            "description": cont.description,
                            "local_lore": permitted_lore,
                        },
                        sources,
                        None,
                    )
            return {"error": "Container not found or not yet visited."}, sources, None

        return {"error": f"Unsupported entity kind '{kind}'."}, sources, None

    if name == "propose_world_lore_entry":
        if len(emitted_proposals) >= MAX_GM_PROPOSALS_PER_TURN:
            return (
                {
                    "status": "limit_reached",
                    "error": f"Maximum of {MAX_GM_PROPOSALS_PER_TURN} Codex proposals per turn reached.",
                },
                sources,
                None,
            )

        try:
            llm_out = GmWorldLoreDraftLLMOutput.model_validate(args)
            draft = WorldLoreNodeDraft(
                title=llm_out.title,
                category=llm_out.category,
                content=llm_out.content,
                entity_tags=list(llm_out.entity_tags),
            )
        except Exception as exc:
            return (
                {"status": "validation_error", "error": f"Invalid Codex entry arguments: {type(exc).__name__}"},
                sources,
                None,
            )

        dupes = find_world_codex_duplicates(
            draft,
            visible_world_nodes,
            base_world_ids=base_world_ids,
        )

        raw_replace_id = str(args.get("replace_lore_id") or "").strip() or None
        validated_replace_id: str | None = None
        requires_gm_mode_for_replace = False
        if raw_replace_id:
            target_existing = next(
                (ln for ln in visible_world_nodes if ln.id == raw_replace_id), None
            )
            if target_existing is not None:
                is_base = _is_base_world_node(
                    target_existing.id,
                    target_existing.campaign_id,
                    target_existing.origin_lore_id,
                    base_world_ids,
                )
                if is_base and not vis.unlock_lore:
                    requires_gm_mode_for_replace = True
                else:
                    validated_replace_id = target_existing.id

        proposal = GmCodexProposal(
            id=f"prop_{uuid.uuid4().hex[:12]}",
            status="pending",
            draft=draft,
            source_turns=list(llm_out.source_turns),
            duplicate_matches=dupes,
            replace_lore_id=validated_replace_id,
            saved_lore_id=None,
            created_at=utc_now_iso(),
        )
        return (
            {
                "status": "proposal_presented",
                "proposal_id": proposal.id,
                "title": draft.title,
                "category": draft.category,
                "duplicate_matches": [
                    {"id": d.id, "title": d.title, "is_base_world": d.is_base_world}
                    for d in dupes
                ],
                "requires_gm_mode_for_replace": requires_gm_mode_for_replace,
                "note": "Proposal confirmation card presented to the player. Do not claim it is saved yet.",
            },
            sources,
            proposal,
        )

    if name == "lookup_game_rules":
        query = str(args.get("query") or "").strip()
        try:
            limit = max(1, min(3, int(args.get("limit") or 2)))
        except (TypeError, ValueError):
            limit = 2

        catalog = load_mechanics_catalog()
        subcat_map = get_subcategory_map()
        if not query:
            topics = [
                {
                    "id": art.id,
                    "title": art.title,
                    "subcategory": (
                        subcat_map[art.subcategory_id].short_label
                        if art.subcategory_id in subcat_map
                        else art.subcategory_id
                    ),
                }
                for art in catalog.articles
            ]
            return (
                {
                    "articles": [],
                    "available_topics": topics,
                    "total_mechanics_articles": len(catalog.articles),
                },
                sources,
                None,
            )

        hits = search_mechanics_articles(query, limit=limit, min_score=1)
        if not hits:
            topics = [
                {
                    "id": art.id,
                    "title": art.title,
                    "subcategory": (
                        subcat_map[art.subcategory_id].short_label
                        if art.subcategory_id in subcat_map
                        else art.subcategory_id
                    ),
                }
                for art in catalog.articles
            ]
            return (
                {
                    "articles": [],
                    "available_topics": topics,
                    "note": "No direct match; retry with a topic title or keyword from available_topics.",
                },
                sources,
                None,
            )

        matched_articles = [art for _, art in hits]
        for art in matched_articles:
            sources.append(GmSourceRef(kind="mechanic", id=art.id, label=art.title))
        return (
            format_mechanics_tool_result(
                matched_articles, subcat_map, len(catalog.articles)
            ),
            sources,
            None,
        )

    if name == "get_movement_plans":
        unit_query = str(args.get("unit_query") or "").strip().lower()
        include_locs = args.get("include_routable_locations", True) is not False
        full_locs, world_edges, active_loc_id, raw_snap, raw_states, reachable_ids = (
            _load_unmasked_world_and_leaf(repo, bundle=bundle, vis=vis)
        )
        loc_by_id = {loc.id: loc for loc in full_locs}
        loc_names = {loc.id: loc.name for loc in full_locs}
        world_ts = raw_snap.world_timestamp
        clock_parseable = is_world_clock_parseable(world_ts)
        rev_ids = set(raw_snap.revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
        raw_parties = list(raw_snap.parties or [])
        npc_parties = [p for p in raw_parties if USER_PARTY_MEMBER_ID not in p.member_ids]
        char_records = bundle.character_records

        def _format_live_routine_state(plan: MovementPlan | None, cur_loc: str) -> dict[str, Any] | None:
            if plan is None or plan.mode != "routine" or not plan.routine_entries:
                return None
            cue = evaluate_routine_schedule_state(
                plan,
                current_location_id=cur_loc,
                world_timestamp=world_ts,
                edges=world_edges,
                valid_location_ids=set(loc_by_id),
                non_secret_reachable_ids=None if vis.unlock_lore else reachable_ids,
            )
            return {
                "cue_kind": cue.cue_kind,
                "target_time": cue.target_time,
                "target_location_id": cue.target_location_id,
                "label": cue.label,
                "scheduled_departure_at": cue.scheduled_departure_at,
                "late_by_minutes": cue.late_by_minutes,
                "approaching_minutes": cue.approaching_minutes,
                "is_at_target_room": cue.is_at_target_room,
                "is_secret_target": cue.is_secret_target,
                "blocked_reason": cue.blocked_reason,
            }

        parties_out: list[dict[str, Any]] = []
        for party in npc_parties:
            p_name = party.name or default_party_name(
                party.member_ids, {cid: c.name for cid, c in char_records.items()}
            )
            member_names = [char_records[m].name if m in char_records else m for m in party.member_ids]
            if unit_query and (
                unit_query not in party.id.lower()
                and unit_query not in p_name.lower()
                and not any(unit_query in mn.lower() for mn in member_names)
            ):
                continue
            loc_hidden = not vis.unlock_lore and party.location_id not in reachable_ids
            masked_mp = (
                party.movement_plan
                if (party.movement_plan is None or vis.unlock_lore)
                else mask_movement_plan_for_player(
                    party.movement_plan,
                    edges=world_edges,
                    revealed_edge_ids=rev_ids,
                    revealed_edge_pairs=rev_pairs,
                    non_secret_reachable_ids=reachable_ids,
                )
            )
            parties_out.append(
                {
                    "party_id": party.id,
                    "name": p_name,
                    "leader_id": party.leader_id,
                    "member_ids": list(party.member_ids),
                    "member_names": member_names,
                    "location_id": SECRET_ROUTINE_LOCATION_SENTINEL if loc_hidden else party.location_id,
                    "location_name": "Unknown location" if loc_hidden else loc_names.get(party.location_id, party.location_id),
                    "shared_goal": party.shared_goal,
                    "movement_plan": masked_mp.model_dump() if masked_mp is not None else None,
                    "routine_state": _format_live_routine_state(party.movement_plan, party.location_id),
                }
            )
            sources.append(GmSourceRef(kind="character", id=party.leader_id, label=p_name))

        solos_out: list[dict[str, Any]] = []
        for cid, char in char_records.items():
            c_party = find_member_party(raw_parties, cid)
            if c_party is not None and USER_PARTY_MEMBER_ID not in c_party.member_ids:
                continue
            if unit_query and unit_query not in cid.lower() and unit_query not in char.name.lower():
                continue
            st = raw_states.get(cid)
            cur_loc = st.current_location_id if st is not None else active_loc_id
            loc_hidden = not vis.unlock_lore and cur_loc not in reachable_ids
            raw_mp = st.movement_plan if st is not None else None
            masked_mp = (
                raw_mp
                if (raw_mp is None or vis.unlock_lore)
                else mask_movement_plan_for_player(
                    raw_mp,
                    edges=world_edges,
                    revealed_edge_ids=rev_ids,
                    revealed_edge_pairs=rev_pairs,
                    non_secret_reachable_ids=reachable_ids,
                )
            )
            solos_out.append(
                {
                    "character_id": cid,
                    "name": char.name,
                    "in_player_party": bool(c_party is not None and USER_PARTY_MEMBER_ID in c_party.member_ids),
                    "location_id": SECRET_ROUTINE_LOCATION_SENTINEL if loc_hidden else cur_loc,
                    "location_name": "Unknown location" if loc_hidden else loc_names.get(cur_loc, cur_loc),
                    "movement_plan": masked_mp.model_dump() if masked_mp is not None else None,
                    "routine_state": _format_live_routine_state(raw_mp, cur_loc),
                }
            )
            sources.append(GmSourceRef(kind="character", id=cid, label=char.name))

        routable_locs = (
            [
                {"id": loc.id, "name": loc.name}
                for loc in full_locs
                if vis.unlock_lore or loc.id in reachable_ids
            ]
            if include_locs
            else []
        )
        return (
            {
                "world_timestamp": world_ts,
                "clock_parseable": clock_parseable,
                "clock_note": (
                    "Clock is parseable; both Mode 2 ('routine') and Mode 1 ('manual') plans are supported."
                    if clock_parseable
                    else "Custom/unparseable calendar; ONLY Mode 1 ('manual') plans are allowed."
                ),
                "active_location_id": active_loc_id,
                "unlock_lore": vis.unlock_lore,
                "parties": parties_out,
                "solo_characters": solos_out,
                "routable_locations": routable_locs,
            },
            sources,
            None,
        )

    if name == "propose_movement_plan":
        if len(emitted_proposals) >= MAX_GM_PROPOSALS_PER_TURN:
            return (
                {
                    "status": "limit_reached",
                    "error": f"Maximum of {MAX_GM_PROPOSALS_PER_TURN} proposals per turn reached.",
                },
                sources,
                None,
            )

        full_locs, world_edges, _active_loc_id, raw_snap, raw_states, reachable_ids = (
            _load_unmasked_world_and_leaf(repo, bundle=bundle, vis=vis)
        )
        allowed_locs = {
            loc.id: loc for loc in full_locs if vis.unlock_lore or loc.id in reachable_ids
        }
        raw_parties = list(raw_snap.parties or [])
        npc_parties = [p for p in raw_parties if USER_PARTY_MEMBER_ID not in p.member_ids]
        char_records = bundle.character_records

        def _resolve_loc(token: Any) -> str | None:
            raw_t = str(token or "").strip()
            if not raw_t:
                return None
            if raw_t in allowed_locs:
                return raw_t
            low = raw_t.casefold()
            for lid in allowed_locs:
                if lid.casefold() == low:
                    return lid
            name_hits = [lid for lid, loc in allowed_locs.items() if loc.name.strip().casefold() == low]
            return name_hits[0] if len(name_hits) == 1 else None

        unit_kind = str(args.get("unit_kind") or "").strip().lower()
        unit_q = str(args.get("unit_id_or_name") or "").strip()
        action_raw = str(args.get("action") or "set").strip().lower()
        if unit_kind not in ("party", "character"):
            return (
                {"status": "validation_error", "error": "unit_kind must be 'party' or 'character'."},
                sources,
                None,
            )
        if not unit_q or unit_q.lower() == USER_PARTY_MEMBER_ID:
            return (
                {"status": "validation_error", "error": "Must name a valid NPC party or solo character."},
                sources,
                None,
            )
        if action_raw not in ("set", "clear"):
            action_raw = "set"
        action: GmMovementPlanAction = action_raw  # type: ignore[assignment]

        unit_id = ""
        unit_name = ""
        existing_raw_plan: MovementPlan | None = None
        if unit_kind == "party":
            ql = unit_q.lower()
            matched_party = next(
                (p for p in npc_parties if p.id.lower() == ql or (p.name and p.name.lower() == ql)),
                None,
            ) or next(
                (p for p in npc_parties if p.name and ql in p.name.lower()),
                None,
            )
            if matched_party is None:
                return (
                    {"status": "validation_error", "error": f"NPC party '{unit_q}' not found on current turn."},
                    sources,
                    None,
                )
            unit_id = matched_party.id
            unit_name = matched_party.name or default_party_name(
                matched_party.member_ids, {cid: c.name for cid, c in char_records.items()}
            )
            existing_raw_plan = matched_party.movement_plan
            sources.append(GmSourceRef(kind="character", id=matched_party.leader_id, label=unit_name))
        else:
            ql = unit_q.lower()
            matched_char = next(
                (c for c in char_records.values() if c.id.lower() == ql or c.name.lower() == ql),
                None,
            ) or next(
                (c for c in char_records.values() if ql in c.name.lower()),
                None,
            )
            if matched_char is None:
                return (
                    {"status": "validation_error", "error": f"Character '{unit_q}' not found in campaign."},
                    sources,
                    None,
                )
            c_party = find_member_party(raw_parties, matched_char.id)
            if c_party is not None:
                if USER_PARTY_MEMBER_ID in c_party.member_ids:
                    err_msg = (
                        f"{matched_char.name} is currently in the player's party and travels with the player. "
                        "They must leave the party before adopting an independent movement plan."
                    )
                else:
                    err_msg = (
                        f"{matched_char.name} belongs to NPC party '{c_party.name or c_party.id}'. "
                        "Propose the movement plan with unit_kind='party' for that party instead."
                    )
                return (
                    {
                        "status": "validation_error",
                        "error": err_msg,
                    },
                    sources,
                    None,
                )
            unit_id = matched_char.id
            unit_name = matched_char.name
            st = raw_states.get(unit_id)
            existing_raw_plan = st.movement_plan if st is not None else None
            sources.append(GmSourceRef(kind="character", id=unit_id, label=unit_name))

        has_hidden = (not vis.unlock_lore) and _plan_has_secret_stops(
            existing_raw_plan, non_secret_reachable_ids=reachable_ids
        )
        rationale = " ".join(str(args.get("rationale") or "").split())[:400]
        clock_parseable = is_world_clock_parseable(raw_snap.world_timestamp)
        validation_warning: str | None = None

        if action == "clear":
            draft = GmMovementPlanProposalDraft(
                unit_kind=unit_kind,  # type: ignore[arg-type]
                unit_id=unit_id,
                unit_name=unit_name,
                action="clear",
                mode=existing_raw_plan.mode if existing_raw_plan is not None else ("routine" if clock_parseable else "manual"),
                rationale=rationale,
            )
        else:
            req_mode_raw = str(args.get("mode") or ("routine" if clock_parseable else "manual")).strip().lower()
            eff_mode: MovementPlanMode = "manual" if req_mode_raw == "manual" else "routine"
            if eff_mode == "routine" and not clock_parseable:
                eff_mode = "manual"
                validation_warning = (
                    "Custom/unparseable calendar: converted Mode 2 routine proposal to Mode 1 manual waypoints."
                )

            try:
                speed = round(
                    max(MIN_UNIT_SPEED_MODIFIER, min(MAX_UNIT_SPEED_MODIFIER, float(args.get("unit_speed_modifier") or 1.0))),
                    2,
                )
            except (TypeError, ValueError):
                speed = 1.0
            try:
                dwell = max(0, min(MAX_DWELL_MINUTES, int(round(float(args.get("dwell_minutes") or DEFAULT_DWELL_MINUTES)))))
            except (TypeError, ValueError):
                dwell = DEFAULT_DWELL_MINUTES
            loop = bool(args.get("loop", False))

            if eff_mode == "routine":
                raw_entries = args.get("routine_entries")
                if not isinstance(raw_entries, list) or not raw_entries:
                    return (
                        {"status": "validation_error", "error": "Mode 2 routine proposals require non-empty `routine_entries`."},
                        sources,
                        None,
                    )
                by_min: dict[int, RoutineEntry] = {}
                rejected_locs: list[str] = []
                for item in raw_entries[:24]:
                    if not isinstance(item, dict):
                        continue
                    raw_loc = item.get("location_id")
                    resolved_loc = _resolve_loc(raw_loc)
                    if not resolved_loc:
                        rejected_locs.append(str(raw_loc or ""))
                        continue
                    try:
                        hh, mm = parse_routine_hhmm(str(item.get("target_time") or ""))
                    except ValueError:
                        return (
                            {
                                "status": "validation_error",
                                "error": f"Invalid routine target_time '{item.get('target_time')}'; expected HH:MM.",
                            },
                            sources,
                            None,
                        )
                    mk = hh * 60 + mm
                    if mk in by_min:
                        return (
                            {
                                "status": "validation_error",
                                "error": f"Duplicate routine time '{format_routine_hhmm(hh, mm)}'; every checkpoint needs a unique HH:MM.",
                            },
                            sources,
                            None,
                        )
                    lbl = " ".join(str(item.get("label") or "").split())[:120] or None
                    by_min[mk] = RoutineEntry(
                        target_time=format_routine_hhmm(hh, mm),
                        location_id=resolved_loc,
                        label=lbl,
                    )
                if rejected_locs:
                    return (
                        {
                            "status": "validation_error",
                            "error": "One or more routine locations are unknown or locked behind secret passages in Player Mode.",
                            "rejected_locations": rejected_locs,
                            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
                        },
                        sources,
                        None,
                    )
                sorted_entries = [by_min[k] for k in sorted(by_min.keys())]
                if not sorted_entries:
                    return (
                        {"status": "validation_error", "error": "No valid routine_entries remained after validation."},
                        sources,
                        None,
                    )
                draft = GmMovementPlanProposalDraft(
                    unit_kind=unit_kind,  # type: ignore[arg-type]
                    unit_id=unit_id,
                    unit_name=unit_name,
                    action="set",
                    mode="routine",
                    routine_entries=sorted_entries,
                    unit_speed_modifier=speed,
                    rationale=rationale,
                )
            else:
                raw_targets = args.get("target_location_ids")
                raw_entries = args.get("routine_entries")
                candidate_tokens: list[Any] = (
                    list(raw_targets)
                    if isinstance(raw_targets, list) and raw_targets
                    else (
                        [e.get("location_id") for e in raw_entries if isinstance(e, dict)]
                        if isinstance(raw_entries, list)
                        else []
                    )
                )
                resolved_targets: list[str] = []
                rejected_locs = []
                for tok in candidate_tokens[:16]:
                    rl = _resolve_loc(tok)
                    if not rl:
                        rejected_locs.append(str(tok or ""))
                    elif not resolved_targets or resolved_targets[-1] != rl:
                        resolved_targets.append(rl)
                if rejected_locs:
                    return (
                        {
                            "status": "validation_error",
                            "error": "One or more waypoints are unknown or locked behind secret passages in Player Mode.",
                            "rejected_locations": rejected_locs,
                            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
                        },
                        sources,
                        None,
                    )
                if not resolved_targets:
                    return (
                        {"status": "validation_error", "error": "Manual route proposals require non-empty `target_location_ids`."},
                        sources,
                        None,
                    )
                draft = GmMovementPlanProposalDraft(
                    unit_kind=unit_kind,  # type: ignore[arg-type]
                    unit_id=unit_id,
                    unit_name=unit_name,
                    action="set",
                    mode="manual",
                    target_location_ids=resolved_targets,
                    loop=bool(loop and len(set(resolved_targets)) >= 2),
                    dwell_minutes=dwell,
                    unit_speed_modifier=speed,
                    rationale=rationale,
                )

        mprop = GmMovementProposal(
            id=f"mprop_{uuid.uuid4().hex[:12]}",
            status="pending",
            draft=draft,
            has_hidden_secret_stops=has_hidden,
            validation_warning=validation_warning,
            created_at=utc_now_iso(),
        )
        return (
            {
                "status": "proposal_ready",
                "proposal_id": mprop.id,
                "unit_kind": draft.unit_kind,
                "unit_id": draft.unit_id,
                "unit_name": draft.unit_name,
                "action": draft.action,
                "mode": draft.mode,
                "has_hidden_secret_stops": has_hidden,
                "validation_warning": validation_warning,
                "note": (
                    "Editable movement plan confirmation card is ready for the player. "
                    "It is NOT applied until they click Confirm."
                ),
            },
            sources,
            mprop,
        )

    return {"error": f"Unknown tool '{name}'."}, sources, None


def _dedupe_sources(sources: list[GmSourceRef]) -> list[GmSourceRef]:
    seen: set[tuple[str, str]] = set()
    out: list[GmSourceRef] = []
    for s in sources:
        key = (s.kind, s.id)
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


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
    active_llm = llm_client_override or llm_client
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

    for round_idx in range(MAX_GM_TOOL_ROUNDS):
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
            if total_tool_calls >= MAX_GM_TOOL_CALLS_PER_TURN:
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
            tool_out, tool_sources, maybe_prop = await execute_gm_tool(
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

    # Max rounds or mid-loop unsupported error reached: hand off clean text synthesis to stream_chat
    yield ("extra_sources", _dedupe_sources(extra_sources))
    yield ("proposals", [p for p in emitted_proposals if isinstance(p, GmCodexProposal)])
    yield (
        "movement_proposals",
        [p for p in emitted_proposals if isinstance(p, GmMovementProposal)],
    )
    yield ("fallback_stream", _build_synthesis_messages(prep.messages, tool_trace))
