"""Phase 5 clerk Stage 0: turn setup, prompt assembly, and parallel/sequential LLM dispatch."""

from __future__ import annotations

import asyncio
import inspect

from app.config import settings
from app.db.repos.turns import resolve_effective_location_props
from app.engine.bundled_activation import filter_eligible_mention_characters
from app.engine.character_agent import resolve_roll_for_character
from app.engine.clerk.context import (
    ClerkTurnContext,
    format_clerk_neighbor_line as _format_clerk_neighbor_line,
    resolve_character_agent_fn,
    resolve_clerk_llm_client,
    resolve_summarize_chunk_structured_fn,
    should_fast_path_passive_bystander,
)
from app.engine.clerk.heuristics import heuristic_world_post_turn_delta
from app.engine.clerk.item_transfers import (
    build_previous_turn_disambiguation_block,
    build_transferable_items_prompt_block,
)
from app.engine.clerk.memories import _extract_heuristic_character_memories
from app.engine.clerk.remote_comms import (
    hydrate_remote_comms_context,
    resolve_clerk_remote_comms_characters,
    run_remote_char_agent_entry,
)
from app.engine.clerk.spatial_access_mutations import (
    build_spatial_access_candidates_prompt_block,
)
from app.engine.clerk.spatial_improviser import resolve_spatial_improvisation_step2
from app.engine.clerk.threshold import (
    append_threshold_roster_entries,
    build_clerk_threshold_visitors_block,
    build_threshold_agent_tasks,
    hydrate_threshold_context,
    resolve_clerk_threshold_characters,
    run_threshold_agents_sequential,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.mentions import decompose_user_message
from app.engine.phase2_context import resolve_character_previous_state
from app.engine.spatial_access import (
    resolve_player_access_inputs,
)
from app.engine.spatial_geometry import (
    CandidateKnownLocation,
    format_candidate_known_locations_block,
    select_candidate_known_locations,
)
from app.engine.telemetry import telemetry_phase_scope
from app.engine.world_clock import (
    advance_world_timestamp,
    describe_world_timestamp,
    parse_world_timestamp,
)
from app.prompts import get_default_prompt, render_template
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import CharacterRecord
from app.schemas.physical import (
    format_physical_state_prompt_value,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    Phase4ProgressEvent,
    Phase4RosterEntry,
    WorldPostTurnDelta,
    build_primary_world_clerk_json_schema,
)
from app.schemas.world import (
    LocationProp,
    LoreNode,
)


def _resolve_scene_and_participants(ctx: ClerkTurnContext) -> None:
    is_narr = ctx.completed_turn.actor_id == "__narrator__"
    is_solo = ctx.completed_turn.actor_id == "__solo__"
    ctx.is_narrator_turn = is_narr
    ctx.is_solo_turn = is_solo
    eff_pov = ctx.effective_pov_actor_id()
    is_persona_pov = ctx.is_persona_pov()
    eff_persona_ctrl_id = ctx.effective_controlled_persona_id()

    def _is_ai_npc(ch: CharacterRecord) -> bool:
        if ch.id in ("__narrator__", "__solo__"):
            return False
        if is_persona_pov and ch.character_scope == "campaign_persona":
            return False
        return not is_controlled_actor(
            ch.id, active_pov_actor_id=eff_pov, persona_character_id=eff_persona_ctrl_id
        )

    if ctx.present_characters is not None:
        scene_chars = [c for c in ctx.present_characters if _is_ai_npc(c)]
    elif not is_narr and not is_solo and ctx.character is not None and _is_ai_npc(ctx.character):
        scene_chars = [ctx.character]
    else:
        scene_chars = []

    if (
        not is_narr and not is_solo
        and (ctx.present_characters is None or len(ctx.present_characters) > 0)
        and ctx.character is not None and _is_ai_npc(ctx.character)
        and all(c.id != ctx.character.id for c in scene_chars)
    ):
        scene_chars = [ctx.character, *scene_chars]

    known_parts = list(ctx.all_participants or scene_chars)
    for ch in scene_chars:
        if all(p.id != ch.id for p in known_parts):
            known_parts.append(ch)
    ctx.scene_characters = scene_chars
    ctx.known_participants = known_parts


def _collect_candidate_secrets_and_locations(ctx: ClerkTurnContext) -> None:
    prior_turns = ctx.prior_branch_turns
    prior_revealed_ids = list(
        dict.fromkeys(
            [
                *(prior_turns[-1].world_snapshot.revealed_lore_ids if prior_turns else []),
                *(ctx.completed_turn.world_snapshot.revealed_lore_ids or []),
            ]
        )
    )
    prior_revealed_set = set(prior_revealed_ids)
    ctx.prior_revealed_ids = prior_revealed_ids
    ctx.prior_revealed_set = prior_revealed_set

    candidate_secrets: list[LoreNode] = []
    for ln in ctx.active_location.lore_nodes or []:
        if ln.category == "secret":
            canon_id = ln.origin_lore_id or ln.id
            if canon_id not in prior_revealed_set and ln.id not in prior_revealed_set:
                candidate_secrets.append(ln)

    prior_revealed_edge_ids_spatial = {
        *(prior_turns[-1].world_snapshot.revealed_edge_ids if prior_turns else []),
        *(ctx.completed_turn.world_snapshot.revealed_edge_ids or []),
        *(ctx.newly_discovered_edge_ids or ()),
    }
    try:
        camp_for_spatial = ctx.repo.get_campaign(ctx.campaign_id)
        ctx.gm_unlocked_spatial = bool(camp_for_spatial.world_settings.unlock_lore)
        ctx.auto_extract_enabled = bool(
            getattr(camp_for_spatial.world_settings, "auto_extract_party_routines", False)
        )
        ctx.auto_extract_appointments_enabled = bool(
            getattr(camp_for_spatial.world_settings, "auto_extract_appointments", False)
        )
    except Exception:
        ctx.gm_unlocked_spatial = False
        ctx.auto_extract_enabled = False
        ctx.auto_extract_appointments_enabled = False

    candidate_known: list[CandidateKnownLocation] = []
    try:
        world_for_secrets = ctx.repo.get_world(
            ctx.world_id, valid_turn_ids=ctx.valid_turn_ids, campaign_id=ctx.campaign_id
        )
        ctx.world_for_secrets = world_for_secrets
        candidate_known = select_candidate_known_locations(
            world_for_secrets,
            ctx.active_location.id,
            ctx.neighbors,
            visited_location_ids=list(ctx.completed_turn.world_snapshot.visited_location_ids or []),
            revealed_edge_ids=prior_revealed_edge_ids_spatial,
            gm_unlocked=ctx.gm_unlocked_spatial,
            user_message=ctx.completed_turn.user_message,
        )
        if ctx.active_location.container_id:
            imm_cont = next(
                (
                    c
                    for c in world_for_secrets.containers
                    if c.id == ctx.active_location.container_id and c.depth == 1
                ),
                None,
            )
            if imm_cont is not None:
                for ln in imm_cont.lore_nodes or []:
                    if ln.category == "secret":
                        canon_id = ln.origin_lore_id or ln.id
                        if canon_id not in prior_revealed_set and ln.id not in prior_revealed_set:
                            candidate_secrets.append(ln)
    except Exception:
        pass

    candidate_secret_map: dict[str, LoreNode] = {ln.id: ln for ln in candidate_secrets}
    for ln in candidate_secrets:
        if ln.origin_lore_id:
            candidate_secret_map.setdefault(ln.origin_lore_id, ln)
    ctx.candidate_known_locations = candidate_known
    ctx.candidate_secrets = candidate_secrets
    ctx.candidate_secret_map = candidate_secret_map


def _build_world_clerk_prompts(ctx: ClerkTurnContext) -> None:
    candidate_secrets_block = ""
    if ctx.candidate_secrets:
        secret_lines = "\n".join(
            f"- id='{ln.id}': {ln.title} — {ln.content[:220]} (tags: {', '.join(ln.entity_tags[:5])})"
            for ln in ctx.candidate_secrets
        )
        candidate_secrets_block = f"\nCandidate Unrevealed Secrets at Current Location:\n{secret_lines}\n"

    visible_props: list[LocationProp] = resolve_effective_location_props(
        ctx.active_location,
        ctx.completed_turn.world_snapshot,
        include_hidden=False,
    )
    ctx.visible_room_props = visible_props
    ctx.visible_prop_by_id = {p.id: p for p in visible_props}

    visible_props_block = ""
    if visible_props:
        prop_lines = "\n".join(
            f"- id='{p.id}': {p.name}" + (f" — {p.note[:160]}" if p.note else "")
            for p in visible_props
        )
        eff_pov = ctx.effective_pov_actor_id()
        holder_options = [f"'{eff_pov or 'player'}' ({ctx.eff_persona_name or 'Player'})"] + [
            f"'{c.id}' ({c.name})" for c in ctx.scene_characters
        ]
        visible_props_block = (
            f"\nVisible Portable Props at Current Location:\n{prop_lines}\n"
            f"Valid Prop Holder IDs: {', '.join(holder_options)}\n"
            "Emit claimed_props ONLY if the narrative prose clearly depicts the player or a co-present NPC picking up, pocketing, or taking one of these props.\n"
        )

    ws_dispatch = ctx.completed_turn.world_snapshot
    p_items, p_bypass, e_items, e_bypass = resolve_player_access_inputs(
        ctx.current_player_state,
        ctx.persona_snapshot if ctx.is_persona_pov() else None,
        ws_dispatch.parties or (),
        ctx.prev_states_by_char,
        active_location_id=ctx.active_location.id,
        player_actor_id=ctx.effective_pov_actor_id(),
        persona_character_id=ctx.effective_controlled_persona_id(),
    )
    neighbor_options = "\n".join(
        _format_clerk_neighbor_line(
            n, active_location_id=ctx.active_location.id,
            edge_block_overrides=ws_dispatch.edge_block_overrides,
            player_items=p_items, player_bypass_links=p_bypass,
            escort_items=e_items, escort_bypass_links=e_bypass,
        )
        for n in ctx.neighbors
    ) or "None"
    existing_flags_str = (
        ", ".join(ctx.completed_turn.world_snapshot.scene_flags)
        if ctx.completed_turn.world_snapshot.scene_flags
        else "None"
    )
    speaker_label = (
        "Narrator"
        if (ctx.is_narrator_turn or ctx.is_solo_turn or ctx.character is None)
        else ctx.character.name
    )
    active_loc_env_str = (
        ", ".join(ctx.active_location.environmental_tags)
        if ctx.active_location.environmental_tags
        else "None"
    )
    player_roster_prefix = "Player Persona" if ctx.is_persona_pov() else "Player (POV)"
    involved_roster_parts = [
        *([f"{player_roster_prefix}: {ctx.eff_persona_name}"] if ctx.eff_persona_name else ["Player"]),
        *[f"{c.name} (id='{c.id}')" for c in ctx.scene_characters],
    ]
    involved_roster_str = ", ".join(dict.fromkeys(involved_roster_parts))

    prev_stance = normalize_physical_stance(
        ctx.current_player_state.physical_stance if ctx.current_player_state is not None else "unspecified"
    )
    prev_context = sanitize_physical_context(
        ctx.current_player_state.physical_context if ctx.current_player_state is not None else ""
    )
    ctx.prev_player_stance = prev_stance
    ctx.prev_player_context = prev_context
    player_start_phys_str = format_physical_state_prompt_value(prev_stance, prev_context) or "unspecified"

    other_known_block = (
        f"Other Known Locations (not directly linked yet):\n"
        f"{format_candidate_known_locations_block(ctx.candidate_known_locations, include_ids=True)}\n"
        if ctx.candidate_known_locations
        else ""
    )
    pre_spatial_intent = ctx.completed_turn.pre_turn.spatial_intent
    pre_target_hint = (ctx.completed_turn.pre_turn.target_location_hint or "").strip()
    pre_hint_suffix = f" (target hint: {pre_target_hint})" if pre_target_hint else ""
    pre_spatial_line = (
        f"Pre-Turn Spatial Intent Hint (non-binding; actual turn prose takes precedence): "
        f"{pre_spatial_intent}{pre_hint_suffix}\n"
    )
    locked_wait = (
        ctx.completed_turn.pre_turn.locked_elapsed_minutes
        if ctx.is_narrator_turn
        else None
    )
    locked_wait_line = ""
    if locked_wait is not None and locked_wait > 0:
        end_clock_note = ""
        if parse_world_timestamp(ctx.current_timestamp) is not None:
            end_ts = advance_world_timestamp(ctx.current_timestamp, int(locked_wait))
            end_clock_note = f" (End Clock: {describe_world_timestamp(end_ts)})"
        locked_wait_line = (
            f"Locked Elapsed Time (deterministic /wait): {int(locked_wait)} minutes"
            f"{end_clock_note}. Do NOT alter elapsed time; evaluate only scene_flags and notable_event_summary.\n"
        )
    transferable_items_block = build_transferable_items_prompt_block(
        persona_name=ctx.eff_persona_name, current_player_state=ctx.current_player_state,
        persona_snapshot=ctx.persona_snapshot if ctx.is_persona_pov() else None,
        scene_characters=ctx.scene_characters, prev_states_by_char=ctx.prev_states_by_char,
        dormant_bundled_character_ids=ctx.dormant_bundled_character_ids,
        is_narrator_turn=ctx.is_narrator_turn,
        is_describe_turn=ctx.completed_turn.user_message.strip().lower().startswith("[describe"),
    )
    spatial_access_candidates_block = build_spatial_access_candidates_prompt_block(ctx, visible_props=visible_props)
    prev_turn_block = build_previous_turn_disambiguation_block(ctx.prior_branch_turns)
    threshold_visitors_block = build_clerk_threshold_visitors_block(ctx)
    ctx.world_system_prompt = render_template(
        ctx.post_turn_prompt_template or get_default_prompt("clerk_post_turn_system"),
        character_name=(ctx.character.name if ctx.character is not None else "Narrator"),
    )
    ctx.world_user_prompt = (
        f"Current In-Game Time (start of this turn): {ctx.current_time_str}\n"
        f"{locked_wait_line}"
        f"Current Location: {ctx.active_location.name} (id='{ctx.active_location.id}')\n"
        f"Current Location Description: {ctx.active_location.description}\n"
        f"Current Location Environmental Tags: {active_loc_env_str}\n"
        f"Present Characters/Persona: {involved_roster_str}\n"
        f"Player Starting Physical State: {player_start_phys_str}\n"
        f"Current Scene Flags: {existing_flags_str}\n"
        f"Known Exits:\n{neighbor_options}\n"
        f"{other_known_block}"
        f"{pre_spatial_line}"
        f"{candidate_secrets_block}"
        f"{visible_props_block}"
        f"{transferable_items_block}"
        f"{spatial_access_candidates_block}"
        f"{threshold_visitors_block}"
        f"{prev_turn_block}\n"
        f"User Message: {ctx.completed_turn.user_message}\n"
        f"{speaker_label} Response:\n{ctx.completed_turn.raw_prose}"
    )


def _resolve_eff_persona_name(ctx: ClerkTurnContext, valid_turn_ids: set[str]) -> tuple[bool, bool]:
    remote_enabled = True
    unlock_lore = False
    ctx.remote_comms_medium = ""
    eff_pov = ctx.effective_pov_actor_id()
    is_persona_pov = ctx.is_persona_pov()
    eff_persona_name: str | None = None
    if not is_persona_pov and eff_pov:
        pov_ch = next((c for c in ctx.known_participants if c.id == eff_pov), None)
        if pov_ch is None and ctx.character is not None and ctx.character.id == eff_pov:
            pov_ch = ctx.character
        if pov_ch is None:
            try:
                pov_ch = ctx.repo.get_character(
                    eff_pov, campaign_id=ctx.campaign_id, valid_turn_ids=valid_turn_ids
                )
            except Exception:
                pov_ch = None
        if pov_ch is not None and pov_ch.name and pov_ch.name.strip():
            eff_persona_name = pov_ch.name.strip()
    if eff_persona_name is None and is_persona_pov and ctx.persona_snapshot and ctx.persona_snapshot.name:
        eff_persona_name = ctx.persona_snapshot.name.strip() or None
    try:
        camp_rec = ctx.repo.get_campaign(ctx.campaign_id)
        remote_enabled = bool(getattr(camp_rec.world_settings, "remote_comms_enabled", True))
        unlock_lore = bool(getattr(camp_rec.world_settings, "unlock_lore", False))
        ctx.remote_comms_medium = getattr(camp_rec.world_settings, "remote_comms_medium", "") or ""
        if eff_persona_name is None and is_persona_pov and camp_rec.persona_snapshot and camp_rec.persona_snapshot.name:
            eff_persona_name = camp_rec.persona_snapshot.name.strip() or None
    except Exception:
        pass
    ctx.eff_persona_name = eff_persona_name
    return remote_enabled, unlock_lore


async def prepare_clerk_context(ctx: ClerkTurnContext) -> None:
    """Populate derived branch history, scene roster, secrets, props, and clerk prompts."""
    ctx.clerk_prof = ctx.profile or settings.clerk_profile
    ctx.eff_dispatch = ctx.dispatch_mode or settings.agent_dispatch_mode
    if hasattr(ctx.repo, "get_system_prompt_override"):
        if ctx.memory_compaction_prompt_template is None:
            mc_ov = ctx.repo.get_system_prompt_override("clerk_memory_compaction_system")
            if mc_ov is not None:
                ctx.memory_compaction_prompt_template = mc_ov.template
        if ctx.routine_extractor_prompt_template is None:
            re_ov = ctx.repo.get_system_prompt_override("routine_extractor_system")
            if re_ov is not None:
                ctx.routine_extractor_prompt_template = re_ov.template
        if ctx.appointment_extractor_prompt_template is None:
            ae_ov = ctx.repo.get_system_prompt_override("appointment_extractor_system")
            if ae_ov is not None:
                ctx.appointment_extractor_prompt_template = ae_ov.template
    try:
        camp_rec_early = ctx.repo.get_campaign(ctx.campaign_id)
        if ctx.persona_character_id is None:
            ctx.persona_character_id = camp_rec_early.persona_character_id
        if ctx.active_pov_actor_id is None:
            ctx.active_pov_actor_id = camp_rec_early.active_pov_actor_id
        if ctx.pov_actor_id is None:
            ctx.pov_actor_id = ctx.completed_turn.pov_actor_id or camp_rec_early.active_pov_actor_id or camp_rec_early.persona_character_id
    except Exception:
        pass
    _resolve_scene_and_participants(ctx)
    resolve_clerk_remote_comms_characters(ctx)
    resolve_clerk_threshold_characters(ctx)

    roster = [Phase4RosterEntry(agent_key="clerk", kind="world_clerk", label="clerk")]
    if not ctx.is_narrator_turn:
        if not ctx.is_solo_turn:
            roster.extend(
                Phase4RosterEntry(agent_key=ch.id, kind="character", label=ch.name, channel="local")
                for ch in ctx.scene_characters
            )
        roster.extend(
            Phase4RosterEntry(agent_key=rc.id, kind="character", label=rc.name, channel="remote_comms")
            for rc in ctx.remote_comms_characters
        )
        append_threshold_roster_entries(ctx, roster)
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_start",
            turn_id=ctx.completed_turn.id,
            dispatch_mode=ctx.eff_dispatch,
            roster=roster,
        )
    )

    branch_turns = ctx.repo.get_branch_turn_chain(ctx.completed_turn.id)
    valid_turn_ids = {t.id for t in branch_turns}
    prior_turns = (
        branch_turns[:-1]
        if branch_turns and branch_turns[-1].id == ctx.completed_turn.id
        else branch_turns
    )
    ctx.branch_turns = branch_turns
    ctx.valid_turn_ids = valid_turn_ids
    ctx.prior_branch_turns = prior_turns
    ctx.prior_elapsed = (
        prior_turns[-1].world_snapshot.campaign_elapsed_minutes if prior_turns else 0
    )

    eff_pov = ctx.effective_pov_actor_id()
    is_persona_pov = ctx.is_persona_pov()
    eff_ctrl_persona = ctx.effective_controlled_persona_id()
    remote_enabled, unlock_lore = _resolve_eff_persona_name(ctx, valid_turn_ids)

    parent_snap = prior_turns[-1].world_snapshot if prior_turns else ctx.completed_turn.world_snapshot
    parent_states = prior_turns[-1].character_states if prior_turns else ctx.completed_turn.character_states
    threshold_allow_ids = {c.id for c in ctx.threshold_characters}
    mention_pool = [
        p for p in ctx.known_participants
        if not (is_persona_pov and p.character_scope == "campaign_persona")
        and not is_controlled_actor(p.id, active_pov_actor_id=eff_pov, persona_character_id=eff_ctrl_persona)
    ]
    eligible_mention_chars = filter_eligible_mention_characters(
        mention_pool,
        present_character_ids={c.id for c in ctx.scene_characters},
        met_character_ids=parent_snap.met_character_ids,
        parties=parent_snap.parties,
        character_states=parent_states,
        unlock_lore=unlock_lore,
        always_allow_character_ids=threshold_allow_ids,
    )
    ctx.decomposed_msg = decompose_user_message(
        ctx.completed_turn.user_message,
        campaign_characters=eligible_mention_chars,
        present_character_ids={c.id for c in ctx.scene_characters},
        allow_remote_mentions=remote_enabled,
        always_allow_character_ids=threshold_allow_ids,
    )
    ctx.player_moved_intent = ctx.completed_turn.pre_turn.spatial_intent != "stay"
    ctx.prev_states_by_char = {
        ch.id: resolve_character_previous_state(prior_turns, ch, ctx.active_location.id, primary_target_id=eff_pov or "user")
        for ch in ctx.scene_characters
    }
    for ch in ctx.scene_characters:
        raw_shards = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, ch.id)
        ctx.raw_shards_by_char[ch.id] = raw_shards
        ctx.active_shards_by_char[ch.id] = [
            s for s in raw_shards if ctx.repo._is_shard_active_on_branch(s, valid_turn_ids)
        ]
    hydrate_remote_comms_context(ctx, prior_turns, valid_turn_ids)
    hydrate_threshold_context(ctx, prior_turns, valid_turn_ids)

    ctx.current_timestamp = ctx.completed_turn.world_snapshot.world_timestamp
    ctx.current_time_str = describe_world_timestamp(ctx.current_timestamp)
    _collect_candidate_secrets_and_locations(ctx)
    _build_world_clerk_prompts(ctx)

    existing_chunks = ctx.repo.get_branch_episodic_chunks(ctx.campaign_id, valid_turn_ids)
    max_summarized_depth = max((c.end_turn_depth for c in existing_chunks), default=-1)
    unsummarized = [
        t
        for t in branch_turns
        if t.depth_index > max_summarized_depth and t.actor_id not in ("__arrival__", "__fast_travel__")
    ]
    wm_limit = (
        ctx.working_memory_turns
        if ctx.working_memory_turns is not None
        else settings.memory_config.working_memory_turns
    )
    ctx.existing_chunks = existing_chunks
    ctx.needs_chunk_summary = len(unsummarized) > wm_limit
    ctx.chunk_slice = (
        unsummarized[: settings.memory_config.episodic_chunk_size]
        if ctx.needs_chunk_summary
        else []
    )
    ctx.char_name_map = {c.id: c.name for c in ctx.known_participants}
    if ctx.character is not None:
        ctx.char_name_map[ctx.character.id] = ctx.character.name
    if eff_pov and ctx.eff_persona_name and eff_pov not in ctx.char_name_map:
        ctx.char_name_map[eff_pov] = ctx.eff_persona_name


async def _compute_world_delta(ctx: ClerkTurnContext) -> WorldPostTurnDelta:
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_agent_start",
            turn_id=ctx.completed_turn.id,
            agent_key="clerk",
            kind="world_clerk",
            label="clerk",
        )
    )
    used_live_llm = False
    try:
        client = resolve_clerk_llm_client()
        clerk_kwargs: dict[str, object] = {"profile": ctx.clerk_prof}
        try:
            sig = inspect.signature(client.complete_structured)
            has_varkw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            if has_varkw or "json_schema" in sig.parameters:
                clerk_kwargs["json_schema"] = build_primary_world_clerk_json_schema()
        except (TypeError, ValueError):
            pass
        with telemetry_phase_scope("phase5_clerk", "World Clerk"):
            w_delta = await client.complete_structured(
                [
                    {"role": "system", "content": ctx.world_system_prompt},
                    {"role": "user", "content": ctx.world_user_prompt},
                ],
                WorldPostTurnDelta,
                **clerk_kwargs,
            )
            used_live_llm = True
    except ContentFilterBlockedError:
        raise
    except Exception:
        if not settings.allow_offline_fallback:
            await ctx.emit_progress(
                Phase4ProgressEvent(
                    event="phase4_agent_error",
                    turn_id=ctx.completed_turn.id,
                    agent_key="clerk",
                    kind="world_clerk",
                    label="clerk",
                    error="World clerk update failed.",
                )
            )
            raise
        w_delta = heuristic_world_post_turn_delta(
            user_message=ctx.completed_turn.user_message,
            raw_prose=ctx.completed_turn.raw_prose,
            pre_turn=ctx.completed_turn.pre_turn,
            active_location=ctx.active_location,
            neighbors=ctx.neighbors,
            current_timestamp=ctx.current_timestamp,
            candidate_secrets=ctx.candidate_secrets,
            prev_player_stance=ctx.prev_player_stance,
            prev_player_context=ctx.prev_player_context,
            visible_location_props=ctx.visible_room_props,
            present_characters=ctx.scene_characters,
            other_known_locations=ctx.candidate_known_locations,
            current_player_state=ctx.current_player_state,
            persona_snapshot=ctx.persona_snapshot if ctx.is_persona_pov() else None,
            prev_states_by_char=ctx.prev_states_by_char,
            dormant_bundled_character_ids=ctx.dormant_bundled_character_ids,
        )
    if used_live_llm:
        w_delta = await resolve_spatial_improvisation_step2(ctx, w_delta)
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_agent_complete",
            turn_id=ctx.completed_turn.id,
            agent_key="clerk",
            kind="world_clerk",
            label="clerk",
            world_delta=w_delta,
        )
    )
    return w_delta


async def _invoke_char_agent(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
    *,
    disruption_note: str | None = None,
) -> CharacterAgentDelta:
    agent_fn = resolve_character_agent_fn()
    kwargs: dict[str, object] = {
        "character": ch,
        "prev_state": ctx.prev_states_by_char[ch.id],
        "completed_turn": ctx.completed_turn,
        "active_location": ctx.active_location,
        "neighbors": ctx.neighbors,
        "present_characters": ctx.scene_characters,
        "all_participants": ctx.known_participants,
        "active_shards": ctx.active_shards_by_char.get(ch.id, []),
        "profile": ctx.clerk_prof,
        "prompt_template": ctx.character_post_turn_prompt_template,
        "extracted_memories_fn": _extract_heuristic_character_memories,
        "persona_name": ctx.eff_persona_name,
        "decomposed_message": ctx.decomposed_msg,
        "campaign_elapsed_minutes": ctx.prior_elapsed,
    }
    try:
        sig = inspect.signature(agent_fn)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if has_varkw or "world_time_label" in sig.parameters:
            kwargs["world_time_label"] = ctx.current_time_str
        if has_varkw or "disruption_note" in sig.parameters:
            kwargs["disruption_note"] = disruption_note
        if has_varkw or "primary_target_id" in sig.parameters:
            kwargs["primary_target_id"] = ctx.effective_pov_actor_id() or "user"
        if has_varkw or "persona_character_id" in sig.parameters:
            kwargs["persona_character_id"] = ctx.persona_character_id
    except (TypeError, ValueError):
        pass
    return await agent_fn(**kwargs)


async def _run_single_char_agent(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
    *,
    disruption_note: str | None = None,
) -> tuple[str, CharacterAgentDelta]:
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_agent_start",
            turn_id=ctx.completed_turn.id,
            agent_key=ch.id,
            kind="character",
            label=ch.name,
        )
    )
    try:
        has_char_roll = (
            resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id) is not None
        )
        if ch.id in ctx.dormant_bundled_character_ids or (
            not disruption_note
            and should_fast_path_passive_bystander(
                ch,
                completed_turn=ctx.completed_turn,
                decomposed_message=ctx.decomposed_msg,
                has_mechanics_roll=has_char_roll,
                player_moved_location=ctx.player_moved_intent,
                dormant_bundled_character_ids=ctx.dormant_bundled_character_ids,
                player_actor_id=ctx.effective_pov_actor_id(),
                persona_character_id=ctx.persona_character_id,
            )
        ):
            ctx.fast_pathed_char_ids.add(ch.id)
            c_delta = CharacterAgentDelta(
                mood_label=ctx.prev_states_by_char[ch.id].mood_label,
                location_transition="stay_here",
            )
        else:
            c_delta = await _invoke_char_agent(ctx, ch, disruption_note=disruption_note)
        await ctx.emit_progress(
            Phase4ProgressEvent(
                event="phase4_agent_complete",
                turn_id=ctx.completed_turn.id,
                agent_key=ch.id,
                kind="character",
                label=ch.name,
                character_delta=c_delta,
            )
        )
        return ch.id, c_delta
    except Exception:
        await ctx.emit_progress(
            Phase4ProgressEvent(
                event="phase4_agent_error",
                turn_id=ctx.completed_turn.id,
                agent_key=ch.id,
                kind="character",
                label=ch.name,
                error="Character state update failed.",
            )
        )
        raise


async def dispatch_clerk_and_character_agents(ctx: ClerkTurnContext) -> None:
    """Execute World Clerk, per-character agents, and chunk summarization per dispatch mode."""
    summarize_fn = resolve_summarize_chunk_structured_fn()

    def _summarize_coro():
        return summarize_fn(
            ctx.chunk_slice,
            ctx.character,
            profile=ctx.clerk_prof,
            prompt_template=ctx.summary_prompt_template,
            character_name_map=ctx.char_name_map,
        )

    if ctx.is_narrator_turn:
        if ctx.needs_chunk_summary:
            if ctx.eff_dispatch == "parallel":
                ctx.world_delta, ctx.summary_output = await asyncio.gather(
                    _compute_world_delta(ctx), _summarize_coro()
                )
            else:
                ctx.world_delta = await _compute_world_delta(ctx)
                ctx.summary_output = await _summarize_coro()
        else:
            ctx.world_delta = await _compute_world_delta(ctx)
        return

    if ctx.eff_dispatch == "parallel":
        char_tasks = [
            *[_run_single_char_agent(ctx, ch) for ch in ctx.scene_characters],
            *[run_remote_char_agent_entry(ctx, rc) for rc in ctx.remote_comms_characters],
            *build_threshold_agent_tasks(ctx),
        ]
        if ctx.needs_chunk_summary:
            gathered = await asyncio.gather(
                _compute_world_delta(ctx),
                _summarize_coro(),
                *char_tasks,
            )
            ctx.world_delta = gathered[0]
            ctx.summary_output = gathered[1]
            for cid, c_delta in gathered[2:]:
                ctx.char_deltas[cid] = c_delta
        else:
            gathered = await asyncio.gather(_compute_world_delta(ctx), *char_tasks)
            ctx.world_delta = gathered[0]
            for cid, c_delta in gathered[1:]:
                ctx.char_deltas[cid] = c_delta
        if ctx.world_delta.major_event is not None:
            wake_chars = [
                ch
                for ch in ctx.scene_characters
                if ch.id not in ctx.dormant_bundled_character_ids
                and (
                    ch.id in ctx.fast_pathed_char_ids
                    or ctx.prev_states_by_char[ch.id].arc_objective is not None
                )
            ]
            if wake_chars:
                me_note = f"Major Event ({ctx.world_delta.major_event.scope}): {ctx.world_delta.major_event.summary}"
                woken = await asyncio.gather(
                    *(
                        _run_single_char_agent(ctx, ch, disruption_note=me_note)
                        for ch in wake_chars
                    )
                )
                for cid, c_delta in woken:
                    ctx.char_deltas[cid] = c_delta
        return

    # Sequential dispatch: strictly 1 LLM request in-flight at a time for single-GPU local servers.
    ctx.world_delta = await _compute_world_delta(ctx)
    seq_disruption = (
        f"Major Event ({ctx.world_delta.major_event.scope}): {ctx.world_delta.major_event.summary}"
        if ctx.world_delta.major_event is not None
        else None
    )
    for ch in ctx.scene_characters:
        cid, c_delta = await _run_single_char_agent(ctx, ch, disruption_note=seq_disruption)
        ctx.char_deltas[cid] = c_delta
    for rc in ctx.remote_comms_characters:
        rcid, rc_delta = await run_remote_char_agent_entry(ctx, rc)
        ctx.char_deltas[rcid] = rc_delta
    await run_threshold_agents_sequential(ctx)
    if ctx.needs_chunk_summary:
        ctx.summary_output = await _summarize_coro()
