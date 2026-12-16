"""Codex, campaign turn, entity, game rules, and Codex proposal tool handlers."""

from __future__ import annotations

import re
from typing import Any
import uuid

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
    _BranchVisibility,
    _collapse_inline,
    _container_breadcrumb,
    _format_character_detail,
    _format_turn_prose_snippet,
    _is_lore_visible,
    _visible_location_exits_for_gm,
    is_turn_visible_to_gm,
    strip_unreceived_whispers_from_user_message,
)
from app.engine.gm_tools.definitions import (
    MAX_GM_PROPOSALS_PER_TURN,
    _facade_attr,
    _is_base_world_node,
)
from app.engine.movement import mask_movement_plan_for_player
from app.schemas.gm import (
    GmChapterProposal,
    GmCodexProposal,
    GmMovementProposal,
    GmSourceRef,
    GmWorldLoreDraftLLMOutput,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LoreNode, WorldLoreNodeDraft

ToolProposal = GmCodexProposal | GmMovementProposal | GmChapterProposal
ToolResult = tuple[dict[str, Any], list[GmSourceRef], ToolProposal | None]


async def _tool_search_world_codex(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    base_world_ids: set[str],
    visible_world_nodes: list[LoreNode],
    args: dict[str, Any],
) -> ToolResult:
    sources: list[GmSourceRef] = []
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


def _tool_get_world_codex_entry(
    *,
    base_world_ids: set[str],
    visible_world_nodes: list[LoreNode],
    args: dict[str, Any],
) -> ToolResult:
    sources: list[GmSourceRef] = []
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


def _build_turn_search_haystack(
    turn: Any, *, include_cognition: bool, vis: _BranchVisibility | None = None
) -> str:
    sections: list[str] = []
    raw_user = (turn.user_message or "").strip()
    if vis is not None and not vis.unlock_lore:
        raw_user = strip_unreceived_whispers_from_user_message(raw_user, turn, vis).strip()
    if raw_user:
        sections.append(f"Player: {raw_user}")
    if (turn.raw_prose or "").strip():
        sections.append(f"Narrative: {(turn.raw_prose or '').strip()}")
    if (turn.user_note or "").strip():
        sections.append(f"Player Note: {(turn.user_note or '').strip()}")
    if include_cognition:
        cog_parts: list[str] = []
        if turn.cognitions:
            for cid, cog in turn.cognitions.items():
                cname = turn.cognition_character_names.get(cid, cid)
                cog_parts.append(f"{cname}: want='{cog.want}' feeling='{cog.feeling}' recall='{cog.recall}'")
        elif turn.cognition and (turn.cognition.want or turn.cognition.feeling or turn.cognition.recall):
            cog_parts.append(
                f"want='{turn.cognition.want}' feeling='{turn.cognition.feeling}' recall='{turn.cognition.recall}'"
            )
        if cog_parts:
            sections.append("Cognition (GM Mode): " + " | ".join(cog_parts))
    return "\n".join(sections)


def _format_kwic_windows(
    haystack: str,
    patterns: list[re.Pattern[str]],
    *,
    max_total_chars: int = 650,
    window_radius: int = 110,
    max_windows: int = 3,
) -> str:
    if not haystack:
        return ""
    spans: list[tuple[int, int]] = []
    for pat in patterns:
        for match in pat.finditer(haystack):
            start = max(0, match.start() - window_radius)
            end = min(len(haystack), match.end() + window_radius)
            spans.append((start, end))
            if len(spans) >= 24:
                break
    if not spans:
        return haystack[:max_total_chars].rstrip() + ("…" if len(haystack) > max_total_chars else "")

    spans.sort()
    merged: list[tuple[int, int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1] + 24:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    chunks: list[str] = []
    used = 0
    for s, e in merged[:max_windows]:
        prefix = "…" if s > 0 else ""
        suffix = "…" if e < len(haystack) else ""
        frag = f"{prefix}{haystack[s:e].strip()}{suffix}"
        if used + len(frag) + 3 > max_total_chars and chunks:
            break
        if len(frag) > max_total_chars and not chunks:
            frag = frag[: max_total_chars - 1].rstrip() + "…"
        chunks.append(frag)
        used += len(frag) + 3
    return " ... ".join(chunks)


def _format_turn_search_entry(
    turn: Any,
    *,
    vis: _BranchVisibility,
    patterns: list[re.Pattern[str]],
    haystack: str,
) -> dict[str, Any]:
    loc_obj = vis.loc_by_id.get(turn.world_snapshot.active_location_id)
    loc_name = loc_obj.name if loc_obj else turn.world_snapshot.active_location_id
    snippet = (
        _format_kwic_windows(haystack, patterns, max_total_chars=650)
        if patterns
        else _format_turn_prose_snippet(
            turn, include_cognition=vis.unlock_lore, vis=vis, max_chars=550
        )
    )
    return {
        "turn_number": turn.depth_index,
        "turn_id": turn.id,
        "timestamp": turn.world_snapshot.world_timestamp,
        "location": loc_name,
        "snippet": snippet,
    }


def _tool_search_campaign_turns(
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
) -> ToolResult:
    sources: list[GmSourceRef] = []
    query = str(args.get("query") or "").strip()
    order_raw = str(args.get("order") or "relevance").strip().lower()
    order = "chronological" if order_raw == "chronological" else "relevance"
    exact_phrase = bool(args.get("exact_phrase", False))
    try:
        limit = max(1, min(10, int(args.get("limit") or 5)))
    except (TypeError, ValueError):
        limit = 5

    q_tokens = [tok for tok in re.findall(r"[^\W_]+", query) if len(tok) >= 2]
    phrase_pat = (
        re.compile(rf"(?<!\w){re.escape(query)}(?!\w)", re.IGNORECASE)
        if query and len(query) >= 2
        else None
    )
    token_pats = [re.compile(rf"(?<!\w){re.escape(tok)}(?!\w)", re.IGNORECASE) for tok in q_tokens]
    active_pats = ([phrase_pat] if (exact_phrase and phrase_pat is not None) else []) or (
        ([phrase_pat] if phrase_pat is not None else []) + token_pats
    )

    matches: list[tuple[int, Any, str]] = []
    for turn in bundle.active_branch_turns:
        if not is_turn_visible_to_gm(turn, vis):
            continue
        haystack = _build_turn_search_haystack(turn, include_cognition=vis.unlock_lore, vis=vis)
        if not query:
            matches.append((0, turn, haystack))
            continue
        if exact_phrase and phrase_pat is not None:
            hits = len(phrase_pat.findall(haystack))
            if hits > 0:
                matches.append((hits + 4, turn, haystack))
            continue
        tok_hits = sum(1 for pat in token_pats if pat.search(haystack))
        phrase_bonus = 4 if (phrase_pat is not None and phrase_pat.search(haystack)) else 0
        score = tok_hits + phrase_bonus
        if score > 0:
            matches.append((score, turn, haystack))

    if not matches:
        return {"turns": [], "total_matches": 0, "first_matching_turn": None}, sources, None

    earliest_item = min(matches, key=lambda item: item[1].depth_index)
    earliest_turn = earliest_item[1]
    earliest_loc = vis.loc_by_id.get(earliest_turn.world_snapshot.active_location_id)
    first_meta = {
        "turn_number": earliest_turn.depth_index,
        "turn_id": earliest_turn.id,
        "timestamp": earliest_turn.world_snapshot.world_timestamp,
        "location": earliest_loc.name if earliest_loc else earliest_turn.world_snapshot.active_location_id,
    }

    if order == "chronological":
        matches.sort(key=lambda item: item[1].depth_index)
        selected = matches[:limit]
    else:
        matches.sort(key=lambda item: (-item[0], -item[1].depth_index))
        selected = matches[:limit]
        if len(matches) > limit and all(item[1].id != earliest_turn.id for item in selected):
            selected = [*selected[:-1], earliest_item]
            selected.sort(key=lambda item: (-item[0], item[1].depth_index))

    turns_out = []
    for _, turn, hay in selected:
        turns_out.append(
            _format_turn_search_entry(turn, vis=vis, patterns=active_pats, haystack=hay)
        )
        sources.append(GmSourceRef(kind="turn", id=turn.id, label=f"Turn {turn.depth_index}"))
    return {
        "turns": turns_out,
        "total_matches": len(matches),
        "first_matching_turn": first_meta,
    }, sources, None


def _tool_get_campaign_turns(
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
) -> ToolResult:
    sources: list[GmSourceRef] = []
    try:
        start_t = int(args.get("start_turn", 0))
        end_t = int(args.get("end_turn", start_t))
    except (TypeError, ValueError):
        return {"error": "Invalid turn range."}, sources, None
    if end_t < start_t:
        start_t, end_t = end_t, start_t
    if end_t - start_t > 5:
        end_t = start_t + 5
    max_turn_chars = 8000 if (end_t - start_t) <= 1 else 2200
    turns_out = []
    for turn in bundle.active_branch_turns:
        if not is_turn_visible_to_gm(turn, vis):
            continue
        if start_t <= turn.depth_index <= end_t:
            turns_out.append(
                {
                    "turn_number": turn.depth_index,
                    "turn_id": turn.id,
                    "detail": _format_turn_prose_snippet(
                        turn, include_cognition=vis.unlock_lore, vis=vis, max_chars=max_turn_chars
                    ),
                }
            )
            sources.append(GmSourceRef(kind="turn", id=turn.id, label=f"Turn {turn.depth_index}"))
    return {"turns": turns_out}, sources, None


def _lookup_entity_persona(
    bundle: CampaignStateBundle,
    query: str,
    *,
    repo: CantinaRepository | None = None,
    vis: _BranchVisibility | None = None,
) -> ToolResult:
    sources: list[GmSourceRef] = []
    persona = bundle.campaign.persona_snapshot
    player_turn_state = bundle.current_persona_turn_state
    stance = player_turn_state.physical_stance if player_turn_state is not None else "unspecified"
    ctx = player_turn_state.physical_context if player_turn_state is not None else ""
    is_switched = vis is not None and not vis.is_persona_pov
    if is_switched and vis is not None:
        if query not in ("player", "you") and repo is not None:
            return _lookup_entity_character(repo, bundle, vis, query)
        pov_id = vis.pov_actor_id
        pov_rec = bundle.character_records.get(pov_id) if pov_id else None
        if pov_rec is not None:
            pov_st = bundle.character_states.get(pov_rec.id)
            eq_list = pov_st.equipped if pov_st is not None else pov_rec.equipped
            inv_list = pov_st.inventory if pov_st is not None else pov_rec.inventory
            sources.append(GmSourceRef(kind="character", id=pov_rec.id, label=pov_rec.name))
            return (
                {
                    "kind": "character",
                    "id": pov_rec.id,
                    "name": pov_rec.name,
                    "tagline": pov_rec.tagline,
                    "bio": pov_rec.character_bio or pov_rec.core_persona,
                    "equipped": [it.name for it in eq_list],
                    "inventory": [it.name for it in inv_list],
                    "physical_stance": pov_st.physical_stance if pov_st is not None else stance,
                    "physical_context": pov_st.physical_context if pov_st is not None else ctx,
                },
                sources,
                None,
            )
        return {"error": "Persona not found."}, sources, None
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
                "physical_stance": stance,
                "physical_context": ctx,
            },
            sources,
            None,
        )
    if persona is None and query in ("player", "you"):
        pov_id = getattr(bundle.campaign, "active_pov_actor_id", None)
        pov_rec = bundle.character_records.get(pov_id) if pov_id else None
        if pov_rec is not None:
            pov_st = bundle.character_states.get(pov_rec.id)
            eq_list = pov_st.equipped if pov_st is not None else pov_rec.equipped
            inv_list = pov_st.inventory if pov_st is not None else pov_rec.inventory
            sources.append(GmSourceRef(kind="character", id=pov_rec.id, label=pov_rec.name))
            return (
                {
                    "kind": "character",
                    "id": pov_rec.id,
                    "name": pov_rec.name,
                    "tagline": pov_rec.tagline,
                    "bio": pov_rec.character_bio or pov_rec.core_persona,
                    "equipped": [it.name for it in eq_list],
                    "inventory": [it.name for it in inv_list],
                    "physical_stance": pov_st.physical_stance if pov_st is not None else stance,
                    "physical_context": pov_st.physical_context if pov_st is not None else ctx,
                },
                sources,
                None,
            )
        return (
            {
                "kind": "persona",
                "id": "user",
                "name": "Player",
                "tagline": "",
                "bio": "",
                "equipped": [it.name for it in (player_turn_state.equipped if player_turn_state else [])],
                "inventory": [it.name for it in (player_turn_state.inventory if player_turn_state else [])],
                "physical_stance": stance,
                "physical_context": ctx,
            },
            sources,
            None,
        )
    return {"error": "Persona not found."}, sources, None


def _lookup_entity_character(
    repo: CantinaRepository,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    query: str,
) -> ToolResult:
    sources: list[GmSourceRef] = []
    matches = [
        c
        for c in bundle.character_records.values()
        if c.id in vis.visible_character_ids
        and (
            query == c.id.lower()
            or query in c.name.lower()
            or any(query == alias.lower() or query in alias.lower() for alias in (c.address_aliases or ()))
        )
    ]
    if not matches:
        return {"error": "Character not found."}, sources, None
    char = matches[0]
    state = bundle.character_states.get(char.id)
    serialized_mp: dict[str, Any] | None = None
    if state is not None and state.movement_plan is not None:
        if vis.unlock_lore:
            serialized_mp = state.movement_plan.model_dump()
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
            serialized_mp = masked_mp.model_dump() if masked_mp is not None else None
    sources.append(GmSourceRef(kind="character", id=char.id, label=char.name))
    return (
        {
            "kind": "character",
            "id": char.id,
            "name": char.name,
            "character_scope": char.character_scope,
            "address_aliases": list(char.address_aliases),
            "physical_stance": state.physical_stance if state is not None else "unspecified",
            "physical_context": state.physical_context if state is not None else "",
            "arc_objective": (
                state.arc_objective.model_dump()
                if state is not None and state.arc_objective is not None
                else None
            ),
            "movement_plan": serialized_mp,
            "summary": _format_character_detail(char, state, vis=vis, detailed=True),
        },
        sources,
        None,
    )


def _tool_get_campaign_entity(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
) -> ToolResult:
    sources: list[GmSourceRef] = []
    kind = str(args.get("kind") or "").strip().lower()
    query = str(args.get("query") or "").strip().lower()
    if not query:
        return {"error": "Entity query is required."}, sources, None
    if kind == "persona":
        return _lookup_entity_persona(bundle, query, repo=repo, vis=vis)
    if kind == "character":
        return _lookup_entity_character(repo, bundle, vis, query)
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


def _tool_propose_world_lore_entry(
    *,
    vis: _BranchVisibility,
    base_world_ids: set[str],
    visible_world_nodes: list[LoreNode],
    args: dict[str, Any],
    emitted_proposals: list[ToolProposal],
) -> ToolResult:
    sources: list[GmSourceRef] = []
    max_props = int(_facade_attr("MAX_GM_PROPOSALS_PER_TURN", MAX_GM_PROPOSALS_PER_TURN))
    if len(emitted_proposals) >= max_props:
        return (
            {
                "status": "limit_reached",
                "error": f"Maximum of {max_props} Codex proposals per turn reached.",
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
            event_timestamp=llm_out.event_timestamp,
            is_major_event=llm_out.is_major_event,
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


def _tool_lookup_game_rules(*, args: dict[str, Any]) -> ToolResult:
    sources: list[GmSourceRef] = []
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
        format_mechanics_tool_result(matched_articles, subcat_map, len(catalog.articles)),
        sources,
        None,
    )
