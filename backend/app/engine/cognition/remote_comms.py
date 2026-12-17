"""Phase 3 remote_comms cognition prompt builder, LLM runner, and heuristic fallback."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import sys

from app.config import settings
from app.engine.affective_engine import ensure_snapshot_care_state, render_zone4_affective_block
from app.engine.choices import build_undirected_cognition_schema, cognition_dispatch_order
from app.engine.cognition.heuristics import select_cognition_recalled_items
from app.engine.cognition.prompt_sections import (
    compute_eligible_excuse_party_ids,
    post_process_cognition_block,
    reorder_excuse_dispatch_characters,
    resolve_phase3_pov_context,
)
from app.engine.cognition.xml_parser import _sanitize_cognition_text, logger
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.mentions import (
    CharacterWhisper,
    DecomposedUserMessage,
    decompose_user_message,
    format_overheard_remote_speech,
)
from app.engine.phase2_context import (
    DiscoveredPersonaView,
    TurnContextBundle,
    build_cognition_recent_turns_tail,
    build_cognition_witnessed_synopsis_strip,
    describe_world_timestamp,
    format_arc_objective_prompt_line,
    format_cognition_item_directives_block,
    format_remote_location_label,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import get_default_prompt, render_template
from app.prompts.defaults import PROMPT_KEY_CHARACTER_COGNITION
from app.schemas.affective import (
    AgencyLevel,
    CategoricalFeelingImpulse,
    CopingLevel,
    FeelingTone,
    IntensityLevel,
    ThreatLevel,
    impulse_from_legacy_floats,
)
from app.schemas.auth import ModelProfile
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    format_item_names,
)
from app.schemas.party import PartyRecord
from app.schemas.turn import (
    EpisodicChunkRecord,
    Phase3ProgressCallback,
    Phase3ProgressEvent,
    Phase3RosterEntry,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import LocationNode, WorldRecord


def _render_remote_roll_section(character: CharacterRecord, pre_turn: PreTurnAnalysis) -> str:
    char_roll = pre_turn.character_rolls.get(character.id)
    if not char_roll:
        return ""
    directive_line = (
        f"- Plan Directive: {char_roll.plan_directive}\n"
        if char_roll.plan_directive
        else f"- Directive: {char_roll.narrative_directive}\n"
    )
    return (
        f"\n=== REMOTE COMMS SOCIAL CHECK OUTCOME FOR {character.name} ===\n"
        f"- Action: {char_roll.action_description} ({char_roll.skill_or_approach}, Role: {char_roll.check_role})\n"
        f"- Result: [{char_roll.outcome_tier}] (d20({char_roll.d20_raw}) + {char_roll.modifier} = {char_roll.total} vs DC {char_roll.difficulty_class})\n"
        f"{directive_line}"
        f"- CRITICAL RULE: Your tactical <plan> MUST reflect this [{char_roll.outcome_tier}] strictly over the comms call.\n"
    )


def _render_remote_known_player_facts(
    character: CharacterRecord, known_persona: DiscoveredPersonaView | None
) -> str:
    if known_persona is None:
        return ""
    lines: list[str] = [f"Player Character ({known_persona.name}):"]
    if known_persona.physical_appearance:
        lines.append(f"- Baseline Appearance: {known_persona.physical_appearance}")
    if known_persona.revealed_age:
        lines.append(f"- Known Age: {known_persona.revealed_age}")
    for lore in known_persona.known_lore:
        lines.append(f"- Known Player Background: [{lore.title}] {lore.content}")
    return (
        f"Known Player Facts & Secrets (epistemically verified for {character.name}):\n"
        + "\n".join(lines)
        + "\n\n"
    )


def _render_remote_directed_block(char_whisper: CharacterWhisper | None) -> str:
    directed_sections: list[str] = []
    if char_whisper:
        if char_whisper.speech_parts:
            s_lines = "\n".join(f'  - "{s}"' for s in char_whisper.speech_parts)
            directed_sections.append(f"Player Dialogue Spoken Over Comms To You:\n{s_lines}")
        if char_whisper.sensory_parts:
            sens_lines = "\n".join(f"  - {s}" for s in char_whisper.sensory_parts)
            directed_sections.append(f"Comms Signal / Vocal Cues Directed To You:\n{sens_lines}")
        if not directed_sections and char_whisper.raw_lines:
            r_lines = "\n".join(f"  - {line}" for line in char_whisper.raw_lines)
            directed_sections.append(f"Incoming Comms Transmission To You:\n{r_lines}")
    return "\n\n".join(directed_sections) if directed_sections else "Incoming Comms Transmission To You:\n  - (Connected on the line.)"


def build_remote_cognition_user_prompt(
    *,
    character: CharacterRecord,
    world: WorldRecord,
    previous_state: CharacterStateSnapshot,
    character_recalled_items: Sequence[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    known_persona: DiscoveredPersonaView | None = None,
    char_whisper: CharacterWhisper | None = None,
    recall_budget_cognition_tokens: int | None = None,
    active_parties: Sequence[PartyRecord] | None = None,
    episodic_chunks: Sequence[EpisodicChunkRecord] | None = None,
    branch_turns: Sequence[TurnNodeRecord] | None = None,
    world_timestamp: str | None = None,
    character_name_map: Mapping[str, str] | None = None,
    remote_comms_medium: str = "",
    primary_target_id: str | None = None,
    player_label: str | None = None,
) -> tuple[str, str]:
    """Construct an epistemically isolated Phase 3 user prompt for a remote_comms participant."""
    loc_label = format_remote_location_label(
        character.id, previous_state, active_parties, world
    )
    effective_recalled = select_cognition_recalled_items(
        [],
        character_recalled_items,
        token_budget=recall_budget_cognition_tokens,
        restrict_shared_to_lore=True,
    )
    recalled_text = "\n".join(
        f"  - [{m.source_type.upper()}] {m.title}: "
        f"{m.short_content if (m.render_form == 'short' and m.short_content) else m.content}"
        for m in effective_recalled
    ) or "  - No specific personal memories triggered on this call."

    roll_text = _render_remote_roll_section(character, pre_turn)
    voice_quotes = [v.snippet for v in character.voice_anchors[:2]]
    eff_primary = (primary_target_id or "").strip() or "user"
    eff_player_label = player_label.strip() if player_label and player_label.strip() else (known_persona.name if known_persona is not None else None)
    prior_care = ensure_snapshot_care_state(previous_state, character.baseline_psyche, primary_target_id=eff_primary)
    affective_block = render_zone4_affective_block(
        prior_care, character_name=character.name, persona_name=eff_player_label,
        character_name_map={}, active_speaker_id=None, co_present_ids=set(), max_npc_edges=0,
        primary_target_id=eff_primary,
    )
    clean_prev_want = (
        _sanitize_cognition_text(previous_state.active_want, field_type="want")
        or character.baseline_psyche.default_want
        or "Assess the call and respond carefully."
    )
    clean_prev_plan = (
        _sanitize_cognition_text(previous_state.active_plan, field_type="plan")
        or character.baseline_psyche.default_plan
        or "Listen closely over the line before committing."
    )
    eff_world_time = (
        world_timestamp.strip()
        if world_timestamp and world_timestamp.strip()
        else (world.global_rules.starting_timestamp or "").strip()
    )
    world_time_line = (
        f"- Current In-World Time: {describe_world_timestamp(eff_world_time)}\n"
        if eff_world_time
        else ""
    )
    arc_obj_line = format_arc_objective_prompt_line(
        previous_state.arc_objective,
        world_timestamp=eff_world_time or None,
        temperament_archetype=character.baseline_psyche.temperament.archetype,
        for_cognition=True,
    )
    witnessed_synopses = build_cognition_witnessed_synopsis_strip(
        episodic_chunks or (),
        branch_turns or (),
        character.id,
        max_tokens=350,
        join_meta=previous_state.join_meta,
    )
    synopsis_section = (
        f"Story So Far (Witnessed Episode Synopses):\n{witnessed_synopses}\n\n"
        if witnessed_synopses
        else ""
    )
    recent_tail_text = build_cognition_recent_turns_tail(
        branch_turns or (),
        episodic_chunks or (),
        character.id,
        present_characters=[character],
        character_name_map=character_name_map,
        max_turns=3,
        max_tokens=300,
        join_meta=previous_state.join_meta,
    )
    recent_tail_section = (
        f"Recent Witnessed Exchanges:\n{recent_tail_text}\n\n" if recent_tail_text else ""
    )
    medium_clean = (remote_comms_medium or "").strip()
    medium_desc = f" via {medium_clean}" if medium_clean else " over remote comms"

    directed_block = _render_remote_directed_block(char_whisper)
    known_facts = _render_remote_known_player_facts(character, known_persona)
    traits_line = f"- Personality Traits: {', '.join(character.personality_traits)}\n" if character.personality_traits else ""
    boundaries_line = f"- Moral Code / Boundaries: {', '.join(character.moral_code)}\n" if character.moral_code else ""
    quirks_line = f"- Quirks & Flaws: {', '.join(character.quirks_flaws)}\n" if character.quirks_flaws else ""

    item_directives_block = format_cognition_item_directives_block(
        previous_state.equipped, previous_state.inventory,
        character_id=character.id, primary_target_id=primary_target_id,
    )
    prompt = (
        f"Character: {character.name} (id='{character.id}', Role in scene: remote_comms — OFF-SITE)\n"
        f"- Current Physical Whereabouts: {loc_label}\n"
        f"- Tagline: {character.tagline}\n"
        f"- Temperament: {character.baseline_psyche.temperament.archetype}\n"
        f"{traits_line}{boundaries_line}{quirks_line}"
        f"- Core Persona: {character.core_persona[:600]}\n"
        f"- Core Drive: {character.baseline_psyche.core_drive}\n"
        f"- Core Fear: {character.baseline_psyche.core_fear}\n"
        f"- Voice Quotes: {', '.join(voice_quotes) or 'None'}\n\n"
        f"Previous Psychological State (Emotional Anchor):\n"
        f"{world_time_line}{affective_block}\n{arc_obj_line}\n"
        f"- Active Want: {clean_prev_want}\n"
        f"- Active Plan: {clean_prev_plan}\n"
        f"*(Anchor guideline: Evolve your emotional stance naturally from this baseline.)*\n\n"
        f"Own Physical Possessions (at {loc_label}):\n"
        f"- Equipped / In-Hand: {', '.join(format_item_names(previous_state.equipped)) or 'None'}\n"
        f"- Carried Inventory: {', '.join(format_item_names(previous_state.inventory)) or 'None'}\n"
        f"{item_directives_block}\n"
        f"Remote Comms Reality Constraints:\n"
        f"- You are OFF-SITE at '{loc_label}', communicating strictly{medium_desc}.\n"
        f"- You CANNOT see or physically touch the player's room, its props, or anyone there, "
        f"and you CANNOT teleport or move into the player's room on this turn.\n\n"
        f"{known_facts}"
        f"{roll_text}"
        f"{synopsis_section}{recent_tail_section}"
        f"Recalled Personal Memories (Synthesize relevant beats into <recall> in under 12 words per bullet):\n"
        f"{recalled_text}\n\n"
        f"{directed_block}"
    )
    return prompt, loc_label


def heuristic_remote_cognition(
    *,
    character: CharacterRecord,
    previous_state: CharacterStateSnapshot,
    pre_turn: PreTurnAnalysis,
    char_whisper: CharacterWhisper | None = None,
    location_label: str = "off-site",
) -> CognitionBlock:
    """Deterministic fallback cognition for an off-site remote_comms participant."""
    char_roll = pre_turn.character_rolls.get(character.id)
    new_valence = previous_state.valence
    new_arousal = previous_state.arousal
    seed = impulse_from_legacy_floats(previous_state.valence, previous_state.arousal)
    h_tone: FeelingTone = seed.tone
    h_intensity: IntensityLevel = seed.intensity
    h_agency: AgencyLevel = seed.agency
    h_threat: ThreatLevel = seed.threat
    h_coping: CopingLevel = seed.coping
    cue = (
        char_whisper.raw_lines[0][:60]
        if char_whisper and char_whisper.raw_lines
        else "incoming remote transmission"
    )
    if char_roll and char_roll.outcome_tier in ("Critical Success", "Clean Success"):
        new_valence = max(-1.0, min(1.0, round(previous_state.valence + 0.15, 2)))
        h_tone = "warm" if new_valence >= 0.25 else "content"
        plan_text = f"- Respond constructively over the comms line from {location_label}.\n- Weigh the proposal seriously without overcommitting."
    elif char_roll and char_roll.outcome_tier in ("Failure with Consequences", "Critical Failure"):
        new_valence = max(-1.0, min(1.0, round(previous_state.valence - 0.15, 2)))
        new_arousal = min(1.0, round(previous_state.arousal + 0.15, 2))
        h_tone = "guarded"
        h_threat = "moderate"
        plan_text = f"- Push back cautiously over comms regarding '{cue}'.\n- Hold position at {location_label} and guard leverage."
    else:
        plan_text = f"- Reply over comms from {location_label} regarding: {cue}.\n- Stay attentive while remaining off-site."

    return CognitionBlock(
        recall=f"- Connected remotely from {location_label}; keeping own objectives in mind.",
        feeling=previous_state.mood_label,
        feeling_tone=h_tone,
        feeling_intensity=h_intensity,
        feeling_agency=h_agency,
        scene_threat=h_threat,
        scene_coping=h_coping,
        valence=new_valence,
        arousal=new_arousal,
        feeling_impulse=CategoricalFeelingImpulse(
            tone=h_tone,
            intensity=h_intensity,
            agency=h_agency,
            threat=h_threat,
            coping=h_coping,
        ),
        want=previous_state.active_want or character.baseline_psyche.default_want,
        plan=plan_text,
        skipped=False,
        roll_outcome_tier=char_roll.outcome_tier if char_roll else None,
        travel_intent="default",
        party_invite_decision=None,
    )


async def run_remote_character_cognition_agent(
    *,
    character: CharacterRecord,
    world: WorldRecord,
    previous_state: CharacterStateSnapshot,
    active_location: LocationNode,
    character_recalled_items: Sequence[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    profile: ModelProfile | None = None,
    system_prompt_template: str | None = None,
    known_persona: DiscoveredPersonaView | None = None,
    char_whisper: CharacterWhisper | None = None,
    recall_budget_cognition_tokens: int | None = None,
    active_parties: Sequence[PartyRecord] | None = None,
    episodic_chunks: Sequence[EpisodicChunkRecord] | None = None,
    branch_turns: Sequence[TurnNodeRecord] | None = None,
    world_timestamp: str | None = None,
    character_name_map: Mapping[str, str] | None = None,
    remote_comms_medium: str = "",
    primary_target_id: str | None = None,
    player_label: str | None = None,
    _fallback_out: list[bool] | None = None,
) -> CognitionBlock:
    """Execute Phase 3 cognition for an off-site remote_comms participant."""
    template = system_prompt_template or get_default_prompt(PROMPT_KEY_CHARACTER_COGNITION)
    appearance_line = (
        f"Physical Appearance: {character.physical_appearance}\n"
        if character.physical_appearance.strip()
        else ""
    )
    system_prompt = render_template(
        template,
        character_name=character.name,
        character_id=character.id,
        world_name=world.name,
        genre=world.global_rules.genre,
        tone=world.global_rules.tone,
        setting_overview=world.global_rules.setting_overview,
        tech_or_magic_rules=world.global_rules.tech_or_magic_rules,
        tagline=character.tagline,
        appearance_section=appearance_line,
        core_persona=character.core_persona,
        core_drive=character.baseline_psyche.core_drive,
        core_fear=character.baseline_psyche.core_fear,
    )
    user_prompt, loc_label = build_remote_cognition_user_prompt(
        character=character,
        world=world,
        previous_state=previous_state,
        character_recalled_items=character_recalled_items,
        pre_turn=pre_turn,
        known_persona=known_persona,
        char_whisper=char_whisper,
        recall_budget_cognition_tokens=recall_budget_cognition_tokens,
        active_parties=active_parties,
        episodic_chunks=episodic_chunks,
        branch_turns=branch_turns,
        world_timestamp=world_timestamp,
        character_name_map=character_name_map,
        remote_comms_medium=remote_comms_medium,
        primary_target_id=primary_target_id,
        player_label=player_label,
    )
    eff_profile = profile or settings.clerk_profile
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
    p3_mod = sys.modules.get("app.engine.phase3_actor")
    active_client = getattr(p3_mod, "llm_client", llm_client) if p3_mod else llm_client
    eff_schema = build_undirected_cognition_schema(travel_intent_enum=[], include_party_invite=False)
    clean_prev_want = _sanitize_cognition_text(previous_state.active_want, field_type="want") or character.baseline_psyche.default_want or "Assess the call."
    clean_prev_plan = _sanitize_cognition_text(previous_state.active_plan, field_type="plan") or character.baseline_psyche.default_plan or "Reply over comms."

    try:
        with telemetry_phase_scope("phase3_cognition", f"Remote Cognition: {character.name}"):
            cog = await active_client.complete_structured(
                messages,
                CognitionBlock,
                profile=eff_profile,
                max_tokens=1024,
                temperature=0.7,
                required_properties=eff_schema.get("required"),
                json_schema=eff_schema,
            )
        processed = post_process_cognition_block(
            cog,
            character=character,
            previous_state=previous_state,
            active_location=active_location,
            resolved_loc_name=loc_label,
            clean_prev_want=clean_prev_want,
            clean_prev_plan=clean_prev_plan,
            choice_resolution=None,
            char_roll=pre_turn.character_rolls.get(character.id),
            travel_intent_enum=[],
            include_party_invite=False,
            eff_parties=list(active_parties or []),
            pre_turn=pre_turn,
        )
        processed.travel_intent = "default"
        processed.choice_compliance = None
        processed.choice_compliance_note = ""
        processed.party_invite_decision = None
        if _fallback_out is not None:
            _fallback_out.append(False)
        return processed
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        logger.warning(
            "Remote cognition failed for %s (%s). Falling back to heuristic: %s",
            character.name.replace("\r", " ").replace("\n", " "),
            character.id.replace("\r", " ").replace("\n", " "),
            type(exc).__name__,
        )
        if _fallback_out is not None:
            _fallback_out.append(True)
        return heuristic_remote_cognition(
            character=character,
            previous_state=previous_state,
            pre_turn=pre_turn,
            char_whisper=char_whisper,
            location_label=loc_label,
        )


async def execute_remote_cognition_entry(
    *,
    context: TurnContextBundle,
    entry: Phase3RosterEntry,
    character: CharacterRecord | None,
    decomp: DecomposedUserMessage,
    profile: ModelProfile | None,
    cognition_system_template: str | None,
    dispatch_mode: str,
    on_progress: Phase3ProgressCallback | None,
    emit_start: bool = True,
) -> tuple[str, CognitionBlock]:
    """Run one remote_comms roster entry and emit Phase 3 SSE lifecycle packets."""
    if not character:
        return entry.character_id, CognitionBlock(skipped=True)
    if emit_start and on_progress:
        await on_progress(
            Phase3ProgressEvent(
                event="phase3_agent_start",
                dispatch_mode=dispatch_mode,
                character_id=entry.character_id,
                character_name=entry.character_name,
                role=entry.role,
            )
        )
    from app.engine.cognition.prompt_sections import resolve_phase3_pov_context

    eff_pov_id, _, eff_player_label = resolve_phase3_pov_context(context)
    known_p = (context.per_character_known_personas or {}).get(character.id)
    char_w = decomp.whispers_by_character_id.get(character.id)
    char_prev = context.all_character_states.get(character.id)
    if char_prev is None:
        from app.engine.phase2_context import resolve_character_previous_state
        char_prev = resolve_character_previous_state(
            context.branch_turns,
            character,
            context.active_location.id,
            primary_target_id=eff_pov_id or "user",
        )
    fb_flags: list[bool] = []
    cog = await run_remote_character_cognition_agent(
        character=character,
        world=context.world,
        previous_state=char_prev,
        active_location=context.active_location,
        character_recalled_items=context.per_character_recalled_items.get(character.id, []),
        pre_turn=context.pre_turn,
        profile=profile,
        system_prompt_template=cognition_system_template,
        known_persona=known_p,
        char_whisper=char_w,
        recall_budget_cognition_tokens=context.recall_budget_cognition_tokens,
        active_parties=context.active_parties,
        episodic_chunks=context.episodic_chunks,
        branch_turns=context.branch_turns,
        world_timestamp=context.leaf_turn.world_snapshot.world_timestamp,
        character_name_map=context.character_name_map,
        remote_comms_medium=getattr(context, "remote_comms_medium", ""),
        primary_target_id=eff_pov_id,
        player_label=eff_player_label,
        _fallback_out=fb_flags,
    )
    if on_progress:
        await on_progress(
            Phase3ProgressEvent(
                event="phase3_agent_complete",
                dispatch_mode=dispatch_mode,
                character_id=entry.character_id,
                character_name=entry.character_name,
                role=entry.role,
                cognition=cog,
                used_fallback=any(fb_flags),
                choice_compliance=None,
                choice_compliance_note="",
            )
        )
    return entry.character_id, cog


async def emit_empty_phase3_events(
    on_progress: Phase3ProgressCallback | None,
    dispatch_mode: str,
) -> None:
    """Emit empty phase3_start/phase3_complete lifecycle events when no agents run."""
    if not on_progress:
        return
    await on_progress(
        Phase3ProgressEvent(event="phase3_start", dispatch_mode=dispatch_mode, roster=[])
    )
    await on_progress(
        Phase3ProgressEvent(
            event="phase3_complete", dispatch_mode=dispatch_mode, cognitions={}, character_names={}
        )
    )


def prepare_phase3_roster_and_decomp(
    context: TurnContextBundle,
    remote_chars: Sequence[CharacterRecord],
    dispatch_mode: str,
    threshold_chars: Sequence[CharacterRecord] = (),
) -> tuple[
    list[Phase3RosterEntry],
    dict[str, CharacterRecord],
    set[str],
    DecomposedUserMessage,
    str,
]:
    """Assemble ordered local, remote_comms, and threshold Phase 3 roster and decomposed messages."""
    choice_target_ids = set(context.pre_turn.choice_resolutions.keys())
    char_lookup: dict[str, CharacterRecord] = {c.id: c for c in context.present_characters}
    for rc in remote_chars:
        char_lookup.setdefault(rc.id, rc)
    for tc in threshold_chars:
        char_lookup.setdefault(tc.id, tc)
    roster: list[Phase3RosterEntry] = []
    eligible_excuse_party_ids: set[str] = set()
    if context.present_characters:
        primary_id = context.pre_turn.active_speaker_id or context.present_characters[0].id
        ordered_characters = cognition_dispatch_order(
            context.present_characters,
            primary_id=primary_id,
            choice_target_ids=choice_target_ids,
        )
        eff_pov_id, eff_ctrl_persona_id, _ = resolve_phase3_pov_context(context)
        eligible_excuse_party_ids = (
            compute_eligible_excuse_party_ids(
                active_parties=context.active_parties, active_location_id=context.active_location.id,
                char_lookup={c.id: c for c in context.present_characters},
                all_character_states=context.all_character_states, branch_turns=context.branch_turns,
                pre_turn=context.pre_turn, world=context.world,
                world_timestamp=context.leaf_turn.world_snapshot.world_timestamp,
                non_secret_reachable_location_ids=context.non_secret_reachable_location_ids,
                player_actor_id=eff_pov_id, persona_character_id=eff_ctrl_persona_id,
            )
            if not context.is_narrator
            else set()
        )
        if dispatch_mode != "parallel" and eligible_excuse_party_ids:
            ordered_characters = reorder_excuse_dispatch_characters(
                ordered_characters,
                active_parties=context.active_parties,
                eligible_excuse_party_ids=eligible_excuse_party_ids,
                choice_target_ids=choice_target_ids,
            )
        roster.extend(
            Phase3RosterEntry(
                character_id=c.id,
                character_name=c.name,
                role="primary_speaker" if c.id == primary_id else "co_present",
            )
            for c in ordered_characters
        )
    present_ids = {c.id for c in context.present_characters}
    remote_ids = {rc.id for rc in remote_chars}
    roster.extend(
        Phase3RosterEntry(
            character_id=rc.id,
            character_name=rc.name,
            role="remote_comms",
        )
        for rc in remote_chars
        if rc.id not in present_ids
    )
    roster.extend(
        Phase3RosterEntry(
            character_id=tc.id,
            character_name=tc.name,
            role="threshold",
        )
        for tc in threshold_chars
        if tc.id not in present_ids and tc.id not in remote_ids
    )
    decomp = getattr(context, "decomposed_message", None)
    if decomp is None:
        thresh_ids = {tc.id for tc in threshold_chars}
        decomp = decompose_user_message(
            context.user_message,
            [*context.present_characters, *remote_chars, *threshold_chars],
            present_character_ids=present_ids,
            allow_remote_mentions=bool(remote_chars),
            always_allow_character_ids=thresh_ids,
        )
    overheard_remote_block = (
        format_overheard_remote_speech(
            decomp,
            remote_character_ids={rc.id for rc in remote_chars},
        )
        if remote_chars
        else ""
    )
    return roster, char_lookup, eligible_excuse_party_ids, decomp, overheard_remote_block
