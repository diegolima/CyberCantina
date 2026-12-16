"""Hybrid RAG + prompt assembly and offline fallback for GM Talk."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from app.config import settings
from app.db.repository import CantinaRepository
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.db.turn_verbatim import extract_turn_id_from_vector_entry_id
from app.engine.game_mechanics import (
    CARRYOVER_MATCH_MIN_SCORE,
    UMBRELLA_MECHANIC_ID,
    format_mechanics_article_prompt_block,
    format_mechanics_directory_block,
    get_mechanics_article,
    get_subcategory_map,
    has_inline_mechanics_trigger,
    search_mechanics_articles,
    wrap_game_mechanics_section,
)
from app.engine.gm_talk.filtering_and_visibility import (
    _BranchVisibility,
    _collapse_inline,
    _collect_permitted_lore,
    _compute_branch_visibility,
    _container_breadcrumb,
    _estimate_tokens,
    _lore_badge,
    is_party_visible_to_gm,
    is_turn_visible_to_gm,
    logger,
)
from app.engine.gm_talk.serialization import (
    _format_character_detail,
    _format_gm_location_props_block,
    _format_movement_plan_summary,
    _format_turn_prose_snippet,
    _safe_gm_loc_label,
    _serialize_pinned_mention,
)
from app.engine.parties import get_player_party
from app.prompts import DEFAULT_GM_TALK_SYSTEM, PROMPT_KEY_GM_TALK_SYSTEM, render_template
from app.schemas.gm import GmChatMessage, GmMentionRef, GmSourceRef
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LoreNode, WorldRecord
from app.security.log_sanitize import sanitize_log_value


@dataclass
class GmPreparedContext:
    """Prepared LLM message list, resolved prompt metadata, and attribution sources."""

    messages: list[dict[str, str]]
    unlock_lore: bool
    pinned_sources: list[GmSourceRef] = field(default_factory=list)
    retrieved_sources: list[GmSourceRef] = field(default_factory=list)
    all_sources: list[GmSourceRef] = field(default_factory=list)
    bundle: CampaignStateBundle | None = None
    mechanics_active: bool = False
    mechanics_explicit: bool = False
    mechanics_needs_non_tool_fallback: bool = False


def _has_recent_mechanic_carryover(prior_gm_messages: list[GmChatMessage]) -> bool:
    """Return True when the latest persisted GM reply cited at least one `mechanic` source."""
    for msg in reversed(prior_gm_messages):
        if msg.role == "assistant":
            return any(src.kind == "mechanic" for src in (msg.sources or []))
    return False


def _resolve_non_tool_mechanics_blocks(
    user_message: str,
    *,
    is_explicit: bool,
) -> tuple[list[str], list[GmSourceRef]]:
    """Deterministically match top 1-2 Game Mechanics articles for non-tool / fallback mode."""
    subcat_map = get_subcategory_map()
    min_score = 1 if is_explicit else CARRYOVER_MATCH_MIN_SCORE
    hits = search_mechanics_articles(user_message, limit=2, min_score=min_score)
    if hits:
        blocks: list[str] = []
        sources: list[GmSourceRef] = []
        for _, art in hits:
            sub = subcat_map.get(art.subcategory_id)
            sub_label = sub.label if sub else art.subcategory_id
            blocks.append(format_mechanics_article_prompt_block(art, sub_label))
            sources.append(GmSourceRef(kind="mechanic", id=art.id, label=art.title))
        return blocks, sources
    if is_explicit:
        return [format_mechanics_directory_block()], []
    return [], []


def apply_non_tool_mechanics_fallback(
    prep: GmPreparedContext,
    user_message: str,
) -> list[GmSourceRef]:
    """Inject deterministic `<game_mechanics>` context if tool calling failed or is unsupported."""
    if not prep.mechanics_needs_non_tool_fallback:
        return []
    blocks, new_sources = _resolve_non_tool_mechanics_blocks(
        user_message,
        is_explicit=prep.mechanics_explicit,
    )
    prep.mechanics_needs_non_tool_fallback = False
    if not blocks:
        return []

    if prep.messages and prep.messages[0].get("role") == "system":
        prep.messages[0] = {
            "role": "system",
            "content": f"{prep.messages[0]['content']}\n\n{wrap_game_mechanics_section(blocks)}",
        }

    existing_keys = {(s.kind, s.id) for s in prep.all_sources}
    added: list[GmSourceRef] = []
    for src in new_sources:
        key = (src.kind, src.id)
        if key in existing_keys:
            continue
        existing_keys.add(key)
        prep.retrieved_sources.append(src)
        prep.all_sources.append(src)
        added.append(src)
    return added


@dataclass
class _ResolvedGmPins:
    pinned_blocks: list[str]
    pinned_sources: list[GmSourceRef]
    mechanics_blocks: list[str]
    pinned_mechanic_ids: set[str]
    mechanics_explicit: bool
    mechanics_active: bool


def _collect_gm_pinned_mentions(
    mentions: list[GmMentionRef],
    user_message: str,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    prior_gm_messages: list[GmChatMessage],
) -> _ResolvedGmPins:
    pinned_blocks: list[str] = []
    pinned_sources: list[GmSourceRef] = []
    seen_pin_keys: set[tuple[str, str]] = set()
    mechanics_blocks: list[str] = []
    pinned_mechanic_ids: set[str] = set()
    has_umbrella_trigger = False
    subcat_map = get_subcategory_map()

    for ref in mentions[:10]:
        key = (ref.kind, ref.id)
        if key in seen_pin_keys:
            continue
        seen_pin_keys.add(key)
        if ref.kind == "mechanic":
            if ref.id == UMBRELLA_MECHANIC_ID:
                has_umbrella_trigger = True
                continue
            art = get_mechanics_article(ref.id)
            if art is not None:
                sub = subcat_map.get(art.subcategory_id)
                sub_label = sub.label if sub else art.subcategory_id
                mechanics_blocks.append(format_mechanics_article_prompt_block(art, sub_label))
                pinned_mechanic_ids.add(art.id)
                pinned_sources.append(GmSourceRef(kind="mechanic", id=art.id, label=art.title))
            continue
        resolved_pin = _serialize_pinned_mention(ref, vis)
        if resolved_pin is not None:
            block_txt, src = resolved_pin
            pinned_blocks.append(block_txt)
            pinned_sources.append(src)

    if has_inline_mechanics_trigger(user_message):
        has_umbrella_trigger = True

    has_carryover = _has_recent_mechanic_carryover(prior_gm_messages)
    mechanics_explicit = bool(pinned_mechanic_ids) or has_umbrella_trigger
    mechanics_active = mechanics_explicit or has_carryover

    if len(seen_pin_keys) < 10:
        turn_by_depth = {t.depth_index: t for t in bundle.active_branch_turns}
        for match in re.finditer(r"@turn\s+(\d+)\b", user_message, re.IGNORECASE):
            if len(seen_pin_keys) >= 10:
                break
            depth = int(match.group(1))
            matched_turn = turn_by_depth.get(depth)
            if matched_turn and ("turn", matched_turn.id) not in seen_pin_keys:
                seen_pin_keys.add(("turn", matched_turn.id))
                resolved_pin = _serialize_pinned_mention(
                    GmMentionRef(kind="turn", id=matched_turn.id, label=f"Turn {depth}"),
                    vis,
                )
                if resolved_pin is not None:
                    block_txt, src = resolved_pin
                    pinned_blocks.append(block_txt)
                    pinned_sources.append(src)

    if len(seen_pin_keys) < 10:
        chapter_by_num = {c.chapter_number: c for c in (bundle.chapters or [])}
        for match in re.finditer(r"@chapter\s+(\d+)\b", user_message, re.IGNORECASE):
            if len(seen_pin_keys) >= 10:
                break
            cnum = int(match.group(1))
            matched_chap = chapter_by_num.get(cnum)
            if matched_chap and ("chapter", matched_chap.id) not in seen_pin_keys:
                seen_pin_keys.add(("chapter", matched_chap.id))
                resolved_pin = _serialize_pinned_mention(
                    GmMentionRef(kind="chapter", id=matched_chap.id, label=f"Chapter {cnum}"),
                    vis,
                )
                if resolved_pin is not None:
                    block_txt, src = resolved_pin
                    pinned_blocks.append(block_txt)
                    pinned_sources.append(src)

    return _ResolvedGmPins(
        pinned_blocks=pinned_blocks,
        pinned_sources=pinned_sources,
        mechanics_blocks=mechanics_blocks,
        pinned_mechanic_ids=pinned_mechanic_ids,
        mechanics_explicit=mechanics_explicit,
        mechanics_active=mechanics_active,
    )


async def _retrieve_gm_rag_context(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    user_message: str,
    mentions: list[GmMentionRef],
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    prior_gm_messages: list[GmChatMessage],
    pinned_sources: list[GmSourceRef],
) -> tuple[list[str], list[GmSourceRef]]:
    permitted_lore_entries = _collect_permitted_lore(vis)
    permitted_lore_by_id: dict[str, tuple[LoreNode, str]] = {
        lore.id: (lore, scope) for lore, scope, _lid, _cid in permitted_lore_entries
    }
    pinned_lore_ids = {s.id for s in pinned_sources if s.kind == "lore"}
    pinned_turn_ids = {s.id for s in pinned_sources if s.kind == "turn"}

    rag_query = user_message.strip()
    if len(rag_query) < 40 and prior_gm_messages:
        last_user = next((m.content for m in reversed(prior_gm_messages) if m.role == "user"), "")
        if last_user:
            rag_query = f"{last_user[:160]} {rag_query}"

    retrieved_blocks: list[str] = []
    retrieved_sources: list[GmSourceRef] = []
    retrieved_ids: set[str] = set()
    rag_tokens = 0
    rag_budget = 1200

    try:
        vec_hits = await repo.vector_store.search_memories(
            queries=[rag_query],
            mentioned_entities=[ref.label for ref in mentions],
            world_id=bundle.campaign.world_id,
            character_id="__gm_talk__",
            campaign_id=campaign_id,
            valid_branch_turn_ids=vis.valid_turn_ids,
            top_k=8,
        )
    except Exception as exc:
        logger.debug(
            "GM Talk vector lookup skipped for campaign '%s': %s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(str(exc)),
        )
        vec_hits = []

    for hit in vec_hits:
        if rag_tokens >= rag_budget:
            break
        if hit.source_type in ("lore", "location_lore", "container_lore"):
            if hit.id in pinned_lore_ids or hit.id in retrieved_ids:
                continue
            permitted = permitted_lore_by_id.get(hit.id)
            if permitted is None:
                continue
            lore, scope_label = permitted
            block = f"- [{_lore_badge(lore, scope_label, vis)}] {lore.title}: {lore.content}"
            tok = _estimate_tokens(block)
            if rag_tokens + tok <= rag_budget or not retrieved_blocks:
                retrieved_blocks.append(block)
                retrieved_sources.append(GmSourceRef(kind="lore", id=lore.id, label=lore.title))
                retrieved_ids.add(lore.id)
                rag_tokens += tok
        elif hit.source_type in ("episodic_chunk", "turn_verbatim"):
            if hit.id in retrieved_ids:
                continue
            tid = extract_turn_id_from_vector_entry_id(hit.id, hit.source_type)
            if tid and (tid in pinned_turn_ids or tid in retrieved_ids):
                continue
            if hit.source_type == "episodic_chunk":
                if not vis.unlock_lore:
                    chunk = next(
                        (
                            c
                            for c in (getattr(bundle, "episodic_chunks", None) or ())
                            if c.id == hit.id or (tid and c.id == tid)
                        ),
                        None,
                    )
                    if chunk is not None and not any(
                        chunk.start_turn_depth <= t.depth_index <= chunk.end_turn_depth
                        and is_turn_visible_to_gm(t, vis)
                        for t in bundle.active_branch_turns
                    ):
                        continue
                block = f"- [Episodic Recap] {hit.title}: {hit.content}"
                fallback_lbl = "Episode"
            else:
                turn_obj = vis.turn_by_id.get(tid) if tid else None
                if not vis.unlock_lore:
                    if turn_obj is None or not is_turn_visible_to_gm(turn_obj, vis):
                        continue
                    safe_snip = _format_turn_prose_snippet(
                        turn_obj, include_cognition=False, vis=vis, max_chars=450
                    )
                    block = f"- [Turn Recap] {hit.title}: {safe_snip}"
                else:
                    block = f"- [Turn Recap] {hit.title}: {hit.content[:450]}"
                fallback_lbl = "Turn"
            tok = _estimate_tokens(block)
            if rag_tokens + tok <= rag_budget or not retrieved_blocks:
                retrieved_blocks.append(block)
                retrieved_sources.append(
                    GmSourceRef(kind="episodic", id=hit.id, label=hit.title or fallback_lbl)
                )
                retrieved_ids.add(hit.id)
                if tid:
                    retrieved_ids.add(tid)
                rag_tokens += tok

    q_tokens = [tok for tok in rag_query.lower().replace("?", " ").replace(",", " ").split() if len(tok) >= 3]
    if q_tokens and rag_tokens < rag_budget:
        kw_matches: list[tuple[int, LoreNode, str]] = []
        for lore, scope_label in permitted_lore_by_id.values():
            if lore.id in pinned_lore_ids or lore.id in retrieved_ids:
                continue
            hay = f"{lore.title} {' '.join(lore.entity_tags)} {lore.content}".lower()
            hits_count = sum(1 for qt in q_tokens if qt in hay)
            if hits_count > 0:
                kw_matches.append((hits_count, lore, scope_label))
        kw_matches.sort(key=lambda item: (-item[0], item[1].title.lower()))
        for _score, lore, scope_label in kw_matches[:5]:
            block = f"- [{_lore_badge(lore, scope_label, vis)}] {lore.title}: {lore.content}"
            tok = _estimate_tokens(block)
            if rag_tokens + tok > rag_budget and retrieved_blocks:
                break
            retrieved_blocks.append(block)
            retrieved_sources.append(GmSourceRef(kind="lore", id=lore.id, label=lore.title))
            retrieved_ids.add(lore.id)
            rag_tokens += tok

    return retrieved_blocks, retrieved_sources


def _format_chapters_toc_block(
    bundle: CampaignStateBundle,
    *,
    gm_tools_enabled: bool,
    max_tokens: int = 800,
) -> str | None:
    """Format a bounded active-branch `<chapters>` table of contents (no novel prose dump)."""
    chapters = list(bundle.chapters or [])
    if not chapters:
        return None

    header = (
        "Active-branch chapters (read-only metadata; full chapter prose and chapter editing require GM Agentic Tools):"
        if not gm_tools_enabled
        else "Active-branch chapters (call `get_campaign_chapter` to read full prose, or `propose_chapter_update` to propose title/summary/prose edits):"
    )
    rows: list[str] = []
    used_tokens = _estimate_tokens(header) + 12
    omitted = 0

    for ch in reversed(chapters):
        title = (ch.title or "").strip() or "(Untitled)"
        summary = _collapse_inline(ch.summary or "", 180)
        edited_tag = ", edited=yes" if ch.user_edited else ""
        line = (
            f"- Chapter {ch.chapter_number} (id={ch.id}): \"{title}\" "
            f"[Turns #{ch.start_turn_depth}–#{ch.end_turn_depth}, {ch.turn_count} turns, "
            f"status={ch.status}{edited_tag}]"
        )
        if summary:
            line = f"{line} — {summary}"
        tok = _estimate_tokens(line)
        if used_tokens + tok > max_tokens and rows:
            omitted += 1
            continue
        rows.append(line)
        used_tokens += tok

    rows.reverse()
    if omitted > 0:
        rows.insert(0, f"- ({omitted} earlier chapter(s) omitted for context budget)")
    return "\n".join([header, *rows])


def _format_gm_pov_summary_lines(
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
) -> list[str]:
    """Render Active Controlled POV (and former AI-controlled Persona if switched) for GM Talk."""
    persona = bundle.campaign.persona_snapshot
    pov_actor = bundle.character_records.get(vis.pov_actor_id) if vis.pov_actor_id else None
    is_switched = bool(
        vis.pov_actor_id
        and pov_actor is not None
        and vis.persona_character_id
        and vis.pov_actor_id != vis.persona_character_id
    )
    if (is_switched or persona is None) and pov_actor is not None:
        pov_st = bundle.character_states.get(pov_actor.id)
        eq_list = pov_st.equipped if pov_st is not None else pov_actor.equipped
        inv_list = pov_st.inventory if pov_st is not None else pov_actor.inventory
        role_lbl = "Currently Played by User" if is_switched else "Cast Character"
        lines = [
            f"Active Controlled POV ({role_lbl}): {pov_actor.name} (id='{pov_actor.id}') — {pov_actor.tagline}\n"
            f"  Bio: {_collapse_inline(pov_actor.character_bio or pov_actor.core_persona, 300)}\n"
            f"  Equipped: {', '.join(it.name for it in eq_list) or 'none'} | "
            f"Inventory: {', '.join(it.name for it in inv_list) or 'none'}"
        ]
        if is_switched and persona is not None:
            lines.append(
                f"Campaign Persona (Currently AI-Controlled NPC): {persona.name} — {persona.tagline}"
            )
        return lines
    if persona is not None:
        return [
            f"Active Controlled POV (Player Persona): {persona.name} — {persona.tagline}\n"
            f"  Bio: {_collapse_inline(persona.persona_bio, 300)}\n"
            f"  Equipped: {', '.join(it.name for it in persona.equipped) or 'none'} | "
            f"Inventory: {', '.join(it.name for it in persona.inventory) or 'none'}"
        ]
    return ["Player Persona: Standard unnamed protagonist"]


def _build_gm_world_scene_and_party_blocks(
    world: WorldRecord,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
) -> tuple[str, str, str]:
    rules = world.global_rules
    snap = bundle.current_world_snapshot
    world_block = "\n".join(
        [
            f"World: {world.name} ({rules.genre} — {rules.tone})",
            f"Overview: {_collapse_inline(rules.setting_overview, 500)}",
            f"World Rules: {_collapse_inline(rules.tech_or_magic_rules, 400)}",
            f"Current In-Game Time: {snap.world_timestamp} (Elapsed: {snap.campaign_elapsed_minutes}m)",
            f"Active Branch Progress: {len(bundle.active_branch_turns)} turn(s), current leaf is Turn {bundle.active_branch_turns[-1].depth_index}",
        ]
    )

    active_cont_path = _container_breadcrumb(bundle.active_location.container_id, vis.cont_by_id)
    present_names = [
        bundle.character_records[cid].name
        for cid in bundle.present_character_ids
        if cid in bundle.character_records
    ]
    scene_lines = [
        f"Current Location: {bundle.active_location.name}",
        f"Container Path: {active_cont_path or 'None (Top-Level)'}",
        f"Description: {bundle.active_location.description}",
        f"Tags: {', '.join(bundle.active_location.environmental_tags) or 'none'}",
        f"Scene Flags: {', '.join(snap.scene_flags) or 'none'}",
        f"Present Characters: {', '.join(present_names) or 'none (player is alone)'}",
    ]
    scene_props_block = _format_gm_location_props_block(
        bundle.active_location, snap, unlock_lore=vis.unlock_lore
    )
    if scene_props_block:
        scene_lines.append(scene_props_block)
    scene_block = "\n".join(scene_lines)

    party_lines = _format_gm_pov_summary_lines(bundle, vis)

    eff_ctrl_persona = vis.persona_character_id if vis.is_persona_pov else None
    player_party = get_player_party(
        snap.parties or [],
        player_actor_id=vis.pov_actor_id,
        persona_character_id=eff_ctrl_persona,
    )
    party_char_ids = [
        mid
        for mid in (player_party.member_ids if player_party else [])
        if not is_controlled_actor(mid, eff_ctrl_persona, vis.pov_actor_id)
    ]
    if party_char_ids:
        party_lines.append(f"Player's Party ({player_party.name if player_party else 'Party'}):")
        for cid in party_char_ids:
            char = bundle.character_records.get(cid)
            if char:
                party_lines.append(
                    _format_character_detail(char, bundle.character_states.get(cid), vis=vis, detailed=False)
                )
    else:
        party_lines.append("Player's Party: Traveling solo (no active party companions).")

    other_present = [
        cid
        for cid in bundle.present_character_ids
        if cid not in party_char_ids
        and not is_controlled_actor(cid, eff_ctrl_persona, vis.pov_actor_id)
    ]
    if other_present:
        party_lines.append("Other Present Characters:")
        for cid in other_present:
            char = bundle.character_records.get(cid)
            if char:
                party_lines.append(
                    _format_character_detail(char, bundle.character_states.get(cid), vis=vis, detailed=False)
                )

    offscreen_lines: list[str] = []
    npc_member_ids: set[str] = set()
    for np_party in snap.parties or []:
        if party_contains_controlled_actor(
            np_party.member_ids,
            persona_character_id=eff_ctrl_persona,
            active_pov_actor_id=vis.pov_actor_id,
        ) or not is_party_visible_to_gm(np_party, vis):
            continue
        npc_member_ids.update(np_party.member_ids)
        if np_party.movement_plan is not None:
            loc_label = _safe_gm_loc_label(np_party.location_id, vis, fallback=np_party.location_id)
            status_str = _format_movement_plan_summary(np_party.movement_plan, vis)
            offscreen_lines.append(
                f"- Group '{np_party.name or np_party.id}' (at {loc_label}): {status_str}"
            )
    for cid, st in (bundle.character_states or {}).items():
        if (
            cid in party_char_ids
            or cid in npc_member_ids
            or cid not in vis.visible_character_ids
            or st.movement_plan is None
        ):
            continue
        char = bundle.character_records.get(cid)
        c_label = char.name if char else cid
        loc_label = _safe_gm_loc_label(st.current_location_id, vis, fallback=st.current_location_id)
        status_str = _format_movement_plan_summary(st.movement_plan, vis)
        offscreen_lines.append(f"- {c_label} (solo at {loc_label}): {status_str}")
    if offscreen_lines:
        party_lines.append("Off-Screen Travel & Routes:\n" + "\n".join(offscreen_lines))

    return world_block, scene_block, "\n".join(party_lines)


def _build_recent_turns_block(
    bundle: CampaignStateBundle,
    *,
    safe_ctx: int,
    working_memory_turns: int,
    include_cognition: bool,
    vis: _BranchVisibility | None = None,
) -> str:
    """Format bounded recent active-branch turns for Neuromancer context."""
    turns_budget = max(800, int(safe_ctx * 0.35))
    n_recent = max(1, int(working_memory_turns or 12))
    visible_turns = (
        [t for t in bundle.active_branch_turns if is_turn_visible_to_gm(t, vis)]
        if vis is not None
        else list(bundle.active_branch_turns)
    )
    turn_blocks_rev: list[str] = []
    turns_tok = 0
    for turn in reversed(visible_turns[-n_recent:]):
        txt = _format_turn_prose_snippet(turn, include_cognition=include_cognition, vis=vis)
        t_tok = _estimate_tokens(txt)
        if turns_tok + t_tok > turns_budget and turn_blocks_rev:
            break
        turn_blocks_rev.append(txt)
        turns_tok += t_tok
    return "\n\n".join(reversed(turn_blocks_rev)) or "No turns recorded yet."


async def build_gm_context_and_messages(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    owner_id: str,
    user_message: str,
    mentions: list[GmMentionRef],
    working_memory_turns: int,
    context_size: int,
    gm_max_tokens: int,
    resolved_prompts: dict[str, str],
    gm_tools_enabled: bool = False,
) -> GmPreparedContext:
    """Assemble spoiler-safe active-branch context, explicit `@` pins, and hybrid RAG for Neuromancer."""
    bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
    vis = _compute_branch_visibility(bundle)
    world = repo.get_world(
        bundle.campaign.world_id,
        valid_turn_ids=vis.valid_turn_ids,
        campaign_id=campaign_id,
    )
    prior_gm_messages: list[GmChatMessage] = repo.list_gm_messages_for_branch(
        campaign_id, vis.valid_turn_ids
    )

    pins = _collect_gm_pinned_mentions(mentions, user_message, bundle, vis, prior_gm_messages)
    retrieved_blocks, retrieved_sources = await _retrieve_gm_rag_context(
        repo,
        campaign_id=campaign_id,
        user_message=user_message,
        mentions=mentions,
        bundle=bundle,
        vis=vis,
        prior_gm_messages=prior_gm_messages,
        pinned_sources=pins.pinned_sources,
    )

    mechanics_needs_non_tool_fallback = False
    if pins.mechanics_active and not pins.pinned_mechanic_ids:
        if gm_tools_enabled:
            mechanics_needs_non_tool_fallback = True
        else:
            mech_blocks, mech_sources = _resolve_non_tool_mechanics_blocks(
                user_message,
                is_explicit=pins.mechanics_explicit,
            )
            pins.mechanics_blocks.extend(mech_blocks)
            retrieved_sources.extend(mech_sources)

    world_block, scene_block, party_block = _build_gm_world_scene_and_party_blocks(
        world, bundle, vis
    )

    safe_ctx = max(2048, int(context_size or 8192))
    recent_turns_block = _build_recent_turns_block(
        bundle,
        safe_ctx=safe_ctx,
        working_memory_turns=working_memory_turns,
        include_cognition=vis.unlock_lore,
        vis=vis,
    )

    if vis.unlock_lore:
        spoiler_policy = (
            "GM MODE ACTIVE (Unlock Lore & Secrets is ON): You have full access to hidden location/container "
            "secrets, unvisited locations, and private character cognition/motivations. Discuss them openly when helpful."
        )
    else:
        spoiler_policy = (
            "SPOILER-SAFE MODE ACTIVE (Unlock Lore & Secrets is OFF): You only see player-known lore, "
            "visited locations/containers, and discovered secrets. Never invent or guess hidden secrets or private NPC thoughts."
        )

    raw_tmpl = resolved_prompts.get(PROMPT_KEY_GM_TALK_SYSTEM) or DEFAULT_GM_TALK_SYSTEM
    try:
        rendered_role = render_template(
            raw_tmpl,
            world_name=world.name,
            spoiler_policy=spoiler_policy,
        )
    except Exception:
        rendered_role = render_template(
            DEFAULT_GM_TALK_SYSTEM,
            world_name=world.name,
            spoiler_policy=spoiler_policy,
        )

    context_sections = [
        rendered_role,
        f"<world>\n{world_block}\n</world>",
        f"<current_scene>\n{scene_block}\n</current_scene>",
        f"<party>\n{party_block}\n</party>",
    ]
    chapters_toc = _format_chapters_toc_block(
        bundle,
        gm_tools_enabled=gm_tools_enabled,
        max_tokens=800,
    )
    if chapters_toc:
        context_sections.append(f"<chapters>\n{chapters_toc}\n</chapters>")
    context_sections.append(f"<recent_turns>\n{recent_turns_block}\n</recent_turns>")
    if pins.pinned_blocks:
        context_sections.append(
            "<referenced_entities>\n" + "\n\n".join(pins.pinned_blocks) + "\n</referenced_entities>"
        )
    if retrieved_blocks:
        context_sections.append(
            "<retrieved_lore>\n" + "\n".join(retrieved_blocks) + "\n</retrieved_lore>"
        )
    if pins.mechanics_blocks:
        context_sections.append(wrap_game_mechanics_section(pins.mechanics_blocks))

    system_content = "\n\n".join(context_sections)

    avail_history_budget = max(
        256,
        safe_ctx
        - gm_max_tokens
        - _estimate_tokens(system_content)
        - _estimate_tokens(user_message)
        - 128,
    )
    history_rev: list[dict[str, str]] = []
    hist_tok = 0
    for msg in reversed(prior_gm_messages):
        m_tok = _estimate_tokens(msg.content) + 12
        if hist_tok + m_tok > avail_history_budget:
            break
        history_rev.append({"role": msg.role, "content": msg.content})
        hist_tok += m_tok

    messages = [
        {"role": "system", "content": system_content},
        *reversed(history_rev),
        {"role": "user", "content": user_message},
    ]
    all_sources = [*pins.pinned_sources, *retrieved_sources]
    return GmPreparedContext(
        messages=messages,
        unlock_lore=vis.unlock_lore,
        pinned_sources=pins.pinned_sources,
        retrieved_sources=retrieved_sources,
        all_sources=all_sources,
        bundle=bundle,
        mechanics_active=pins.mechanics_active,
        mechanics_explicit=pins.mechanics_explicit,
        mechanics_needs_non_tool_fallback=mechanics_needs_non_tool_fallback,
    )


def build_offline_gm_reply(
    user_message: str,
    prep: GmPreparedContext,
) -> str:
    """Deterministic grounded fallback reply used when `allow_offline_fallback` is enabled."""
    bundle = prep.bundle
    loc_name = bundle.active_location.name if bundle else "Current Location"
    turn_count = len(bundle.active_branch_turns) if bundle else 0
    mode_label = "GM Mode (Secrets Unlocked)" if prep.unlock_lore else "Spoiler-Safe Mode"
    pins = ", ".join(s.label for s in prep.pinned_sources) or "none"
    retrieved = ", ".join(s.label for s in prep.retrieved_sources) or "none"
    return (
        f"**Neuromancer ({mode_label})**\n\n"
        f"- **Current Location:** {loc_name}\n"
        f"- **Active Branch Turns:** {turn_count}\n"
        f"- **Pinned References:** {pins}\n"
        f"- **Retrieved Lore:** {retrieved}\n\n"
        f"Offline fallback response to: _{_collapse_inline(user_message, 140)}_"
    )


def is_offline_fallback_enabled() -> bool:
    """Expose `settings.allow_offline_fallback` cleanly for GM routes."""
    return bool(settings.allow_offline_fallback)
