"""Phase 3 threshold cognition prompt builder, capability clamping, LLM runner, and fallback."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import sys
from typing import Any

from app.config import settings
from app.engine.affective_engine import ensure_snapshot_care_state, render_zone4_affective_block
from app.engine.choices import build_undirected_cognition_schema
from app.engine.cognition.heuristics import select_cognition_recalled_items
from app.engine.cognition.prompt_sections import post_process_cognition_block
from app.engine.cognition.xml_parser import _sanitize_cognition_text, logger
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.mentions import CharacterWhisper
from app.engine.phase2_context import (
    DiscoveredPersonaView,
    TurnContextBundle,
    build_cognition_recent_turns_tail,
    build_cognition_witnessed_synopsis_strip,
    can_npc_open_threshold_edge,
    describe_world_timestamp,
    format_arc_objective_prompt_line,
    format_cognition_item_directives_block,
    format_remote_location_label,
    resolve_character_previous_state,
)
from app.engine.spatial_access import (  # noqa: F401
    MultiOccupantDoorOutcome,
    clamp_door_decision_for_capability,
    resolve_multi_occupant_door_outcome,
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
from app.schemas.spatial_links import DoorDecision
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

_ALL_DOOR_DECISIONS: tuple[DoorDecision, ...] = (
    "admit_once",
    "unlock_door",
    "step_out",
    "talk_through_door",
    "ignore_silent",
)
_LOCKED_IN_DOOR_DECISIONS: tuple[DoorDecision, ...] = (
    "talk_through_door",
    "ignore_silent",
)


def build_threshold_cognition_schema(can_open: bool) -> dict[str, Any]:
    """Build structured JSON Schema for Phase 3 threshold cognition including `door_decision`."""
    schema = build_undirected_cognition_schema(travel_intent_enum=[], include_party_invite=False)
    allowed = list(_ALL_DOOR_DECISIONS if can_open else _LOCKED_IN_DOOR_DECISIONS)
    props = dict(schema.get("properties", {}))
    props["door_decision"] = {
        "type": "string",
        "enum": allowed,
        "description": (
            "Your decision regarding the barrier between you and the caller outside."
            if can_open
            else "You CANNOT open/unlock this barrier from inside; choose strictly talk_through_door or ignore_silent."
        ),
    }
    req = list(schema.get("required", []))
    if "door_decision" not in req:
        req.append("door_decision")
    schema["properties"] = props
    schema["required"] = req
    return schema


def _render_threshold_known_player_facts(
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


def build_threshold_cognition_user_prompt(
    *,
    character: CharacterRecord,
    world: WorldRecord,
    previous_state: CharacterStateSnapshot,
    active_location: LocationNode,
    character_recalled_items: Sequence[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    known_persona: DiscoveredPersonaView | None = None,
    char_whisper: CharacterWhisper | None = None,
    public_message: str = "",
    recall_budget_cognition_tokens: int | None = None,
    active_parties: Sequence[PartyRecord] | None = None,
    episodic_chunks: Sequence[EpisodicChunkRecord] | None = None,
    branch_turns: Sequence[TurnNodeRecord] | None = None,
    world_timestamp: str | None = None,
    character_name_map: Mapping[str, str] | None = None,
    can_open: bool = True,
    barrier_obstacles: Sequence[str] = (),
    primary_target_id: str | None = None,
    player_label: str | None = None,
) -> tuple[str, str]:
    """Construct epistemically isolated user prompt for an adjacent locked-room threshold occupant."""
    loc_label = format_remote_location_label(character.id, previous_state, active_parties, world)
    clean_prev_want = _sanitize_cognition_text(previous_state.active_want, field_type="want") or "Assess who is at the door."
    clean_prev_plan = _sanitize_cognition_text(previous_state.active_plan, field_type="plan") or "Listen from inside before deciding."
    recalled_items = select_cognition_recalled_items(
        (),
        character_recalled_items,
        token_budget=recall_budget_cognition_tokens,
    )
    recalled_text = (
        "\n".join(
            f"- [{m.source_type}] {m.title}: "
            f"{m.short_content if (m.render_form == 'short' and m.short_content) else m.content}"
            for m in recalled_items
        )
        if recalled_items
        else "None"
    )

    eff_world_time = (
        world_timestamp.strip()
        if world_timestamp and world_timestamp.strip()
        else (world.global_rules.starting_timestamp or "").strip()
    )
    world_time_line = f"- World Time: {describe_world_timestamp(eff_world_time)}\n" if eff_world_time else ""
    eff_primary = (primary_target_id or "").strip() or "user"
    eff_player_label = player_label.strip() if player_label and player_label.strip() else (known_persona.name if known_persona is not None else None)
    care_state = ensure_snapshot_care_state(previous_state, character.baseline_psyche, primary_target_id=eff_primary)
    affective_block = render_zone4_affective_block(
        care_state, character_name=character.name, persona_name=eff_player_label,
        character_name_map={}, active_speaker_id=None, co_present_ids=set(), max_npc_edges=0,
        primary_target_id=eff_primary,
    )
    arc_obj_line = format_arc_objective_prompt_line(
        previous_state.arc_objective,
        world_timestamp=eff_world_time or None,
        temperament_archetype=character.baseline_psyche.temperament.archetype,
        for_cognition=True,
    )

    witnessed_synopses = build_cognition_witnessed_synopsis_strip(
        episodic_chunks or (), branch_turns or (), character.id, max_tokens=300, join_meta=previous_state.join_meta,
    )
    synopsis_section = f"Story So Far (Witnessed Episode Synopses):\n{witnessed_synopses}\n\n" if witnessed_synopses else ""
    recent_tail_text = build_cognition_recent_turns_tail(
        branch_turns or (), episodic_chunks or (), character.id, present_characters=[character],
        character_name_map=character_name_map, max_turns=3, max_tokens=260, join_meta=previous_state.join_meta,
    )
    recent_tail_section = f"Recent Witnessed Exchanges:\n{recent_tail_text}\n\n" if recent_tail_text else ""

    heard_lines: list[str] = []
    if char_whisper:
        if char_whisper.speech_parts:
            heard_lines.extend(f'- Spoken outside to you: "{s}"' for s in char_whisper.speech_parts)
        if char_whisper.sensory_parts:
            heard_lines.extend(f"- Audible/knock cue: {s}" for s in char_whisper.sensory_parts)
    if public_message and public_message.strip():
        heard_lines.append(f"- Player knock/call from outside ({active_location.name}): {public_message.strip()}")
    heard_block = "\n".join(heard_lines) if heard_lines else f"- Knocking/calling at your door from {active_location.name}."

    decision_guide = (
        "Allowed `door_decision` values (you CAN open/unlock this door from your side):\n"
        "- admit_once: Open the door briefly to let them inside, keeping the lock/barrier policy intact.\n"
        "- unlock_door: Unlock/unbolt the door so passage remains open.\n"
        "- step_out: Step outside through the door to meet them while keeping your room locked behind you.\n"
        "- talk_through_door: Speak verbally through the closed barrier without opening it.\n"
        "- ignore_silent: Stay completely quiet and hidden; do not reveal yourself."
        if can_open
        else "Allowed `door_decision` values (CRITICAL — barrier is LOCKED against you from inside; you lack keys/clearance to open it):\n"
        "- talk_through_door: Call/reply verbally through the closed door.\n"
        "- ignore_silent: Stay silent and unresponsive."
    )
    known_facts = _render_threshold_known_player_facts(character, known_persona)
    char_roll = pre_turn.character_rolls.get(character.id)
    roll_line = (
        f"\nMechanical Roll ({char_roll.action_description}): [{char_roll.outcome_tier}]\n"
        if char_roll
        else ""
    )
    voice_quotes = [v.snippet.strip() for v in character.voice_anchors[:2] if v.snippet and v.snippet.strip()]

    obs_clean = [o.strip() for o in barrier_obstacles if o and o.strip()]
    obstacles_line = (
        f"- Barrier Obstacles / Physical Details: {', '.join(obs_clean)}\n"
        if obs_clean
        else ""
    )
    item_directives_block = format_cognition_item_directives_block(
        previous_state.equipped, previous_state.inventory,
        character_id=character.id, primary_target_id=primary_target_id,
    )
    prompt = (
        f"Character: {character.name} (id='{character.id}', Role: threshold — behind locked barrier)\n"
        f"- Your Current Room: {loc_label}\n"
        f"- Tagline: {character.tagline}\n"
        f"- Temperament: {character.baseline_psyche.temperament.archetype}\n"
        f"- Core Persona: {character.core_persona[:550]}\n"
        f"- Voice Quotes: {', '.join(voice_quotes) or 'None'}\n\n"
        f"Previous Psychological State:\n"
        f"{world_time_line}{affective_block}\n{arc_obj_line}\n"
        f"- Active Want: {clean_prev_want}\n"
        f"- Active Plan: {clean_prev_plan}\n\n"
        f"Own Physical Possessions (inside {loc_label}):\n"
        f"- Equipped / In-Hand: {', '.join(format_item_names(previous_state.equipped)) or 'None'}\n"
        f"- Carried Inventory: {', '.join(format_item_names(previous_state.inventory)) or 'None'}\n"
        f"{item_directives_block}\n"
        f"Threshold Epistemic & Door Rules:\n"
        f"- You are INSIDE '{loc_label}'. The caller is outside in '{active_location.name}' behind a closed/locked barrier.\n"
        f"{obstacles_line}"
        f"- You CANNOT see into '{active_location.name}' or know unvoiced thoughts on the other side.\n"
        f"{decision_guide}\n\n"
        f"{known_facts}{roll_line}{synopsis_section}{recent_tail_section}"
        f"Recalled Memories:\n{recalled_text}\n\n"
        f"Sounds / Speech Audible Through the Barrier:\n{heard_block}"
    )
    return prompt, loc_label


def heuristic_threshold_cognition(
    *,
    character: CharacterRecord,
    previous_state: CharacterStateSnapshot,
    pre_turn: PreTurnAnalysis,
    can_open: bool,
    location_label: str = "inside locked room",
    primary_target_id: str | None = None,
) -> CognitionBlock:
    """Deterministic CARE-aware fallback cognition for a threshold occupant."""
    eff_primary = (primary_target_id or "").strip() or "user"
    care = ensure_snapshot_care_state(
        previous_state, character.baseline_psyche, primary_target_id=eff_primary
    )
    user_edge = care.relations.get(eff_primary) or care.relations.get("user")
    trust = user_edge.trust if user_edge is not None else 0.0
    char_roll = pre_turn.character_rolls.get(character.id)
    seed = impulse_from_legacy_floats(previous_state.valence, previous_state.arousal)
    h_tone: FeelingTone = seed.tone
    h_intensity: IntensityLevel = seed.intensity
    h_agency: AgencyLevel = seed.agency
    h_threat: ThreatLevel = seed.threat
    h_coping: CopingLevel = seed.coping

    if trust <= -0.35 or (char_roll and char_roll.outcome_tier == "Critical Failure"):
        raw_dec: DoorDecision = "ignore_silent"
        plan_text = f"- Remain quiet behind the door in {location_label}.\n- Refuse to reveal your presence or unbolt the barrier."
        h_tone = "guarded"
    elif trust >= 0.65 and can_open:
        raw_dec = "unlock_door"
        plan_text = f"- Walk over and unbolt the door of {location_label}.\n- Welcome the caller openly."
        h_tone = "warm"
    elif (trust >= 0.25 or (char_roll and char_roll.outcome_tier in ("Clean Success", "Critical Success"))) and can_open:
        raw_dec = "admit_once"
        plan_text = f"- Crack open the door of {location_label} to admit the caller inside.\n- Keep the security latch intact behind them."
        h_tone = "content"
    else:
        raw_dec = "talk_through_door"
        plan_text = f"- Answer cautiously through the closed door of {location_label}.\n- Assess their intentions before deciding whether to open."

    eff_dec = clamp_door_decision_for_capability(raw_dec, can_open)
    return CognitionBlock(
        recall=f"- Someone is knocking or calling at the locked door to {location_label}.",
        feeling=previous_state.mood_label,
        feeling_tone=h_tone,
        feeling_intensity=h_intensity,
        feeling_agency=h_agency,
        scene_threat=h_threat,
        scene_coping=h_coping,
        valence=previous_state.valence,
        arousal=previous_state.arousal,
        feeling_impulse=CategoricalFeelingImpulse(
            tone=h_tone, intensity=h_intensity, agency=h_agency, threat=h_threat, coping=h_coping,
        ),
        want=previous_state.active_want or character.baseline_psyche.default_want or "Decide how to answer the door.",
        door_decision=eff_dec,
        plan=plan_text,
        skipped=False,
        roll_outcome_tier=char_roll.outcome_tier if char_roll else None,
        travel_intent="default",
        party_invite_decision=None,
    )


def _collect_barrier_obstacles(edges: Sequence[Any], loc_a: str, loc_b: str) -> list[str]:
    obstacles: list[str] = []
    seen: set[str] = set()
    pair = {loc_a, loc_b}
    for edge in edges:
        if {edge.from_location_id, edge.to_location_id} == pair:
            for obs in edge.obstacles:
                clean_o = obs.strip()
                if clean_o and clean_o not in seen:
                    seen.add(clean_o)
                    obstacles.append(clean_o)
    return obstacles


async def execute_threshold_cognition_entry(
    *,
    context: TurnContextBundle,
    entry: Phase3RosterEntry,
    character: CharacterRecord | None,
    decomp: Any,
    profile: ModelProfile | None,
    cognition_system_template: str | None,
    dispatch_mode: str,
    on_progress: Phase3ProgressCallback | None,
    emit_start: bool = True,
) -> tuple[str, CognitionBlock]:
    """Run one threshold-role Phase 3 occupant cognition entry and emit SSE lifecycle packets."""
    if not character:
        return entry.character_id, CognitionBlock(skipped=True)
    if emit_start and on_progress:
        await on_progress(
            Phase3ProgressEvent(
                event="phase3_agent_start",
                dispatch_mode=dispatch_mode,
                character_id=entry.character_id,
                character_name=entry.character_name,
                role="threshold",
            )
        )

    from app.engine.cognition.prompt_sections import resolve_phase3_pov_context

    eff_pov_id, _, eff_player_label = resolve_phase3_pov_context(context)
    char_prev = context.all_character_states.get(character.id) or resolve_character_previous_state(
        context.branch_turns, character, context.active_location.id, primary_target_id=eff_pov_id or "user",
    )
    can_open = can_npc_open_threshold_edge(
        npc_location_id=char_prev.current_location_id,
        player_location_id=context.active_location.id,
        npc_state=char_prev,
        edges=context.world.edges,
        edge_block_overrides=getattr(context.leaf_turn.world_snapshot, "edge_block_overrides", None) or {},
    )
    barrier_obstacles = _collect_barrier_obstacles(
        context.world.edges, char_prev.current_location_id, context.active_location.id
    )
    template = cognition_system_template or get_default_prompt(PROMPT_KEY_CHARACTER_COGNITION)
    appearance_line = f"Physical Appearance: {character.physical_appearance}\n" if character.physical_appearance.strip() else ""
    system_prompt = render_template(
        template,
        character_name=character.name, character_id=character.id, world_name=context.world.name,
        genre=context.world.global_rules.genre, tone=context.world.global_rules.tone,
        setting_overview=context.world.global_rules.setting_overview,
        tech_or_magic_rules=context.world.global_rules.tech_or_magic_rules,
        tagline=character.tagline, appearance_section=appearance_line,
        core_persona=character.core_persona,
        core_drive=character.baseline_psyche.core_drive,
        core_fear=character.baseline_psyche.core_fear,
    )
    known_p = (context.per_character_known_personas or {}).get(character.id)
    char_w = decomp.whispers_by_character_id.get(character.id) if decomp else None
    pub_text = decomp.public_text if decomp else context.user_message
    user_prompt, loc_label = build_threshold_cognition_user_prompt(
        character=character,
        world=context.world,
        previous_state=char_prev,
        active_location=context.active_location,
        character_recalled_items=context.per_character_recalled_items.get(character.id, []),
        pre_turn=context.pre_turn,
        known_persona=known_p,
        char_whisper=char_w,
        public_message=pub_text,
        recall_budget_cognition_tokens=context.recall_budget_cognition_tokens,
        active_parties=context.active_parties,
        episodic_chunks=context.episodic_chunks,
        branch_turns=context.branch_turns,
        world_timestamp=context.leaf_turn.world_snapshot.world_timestamp,
        character_name_map=context.character_name_map,
        can_open=can_open,
        barrier_obstacles=barrier_obstacles,
        primary_target_id=eff_pov_id,
        player_label=eff_player_label,
    )
    eff_profile = profile or settings.clerk_profile
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
    p3_mod = sys.modules.get("app.engine.phase3_actor")
    active_client = getattr(p3_mod, "llm_client", llm_client) if p3_mod else llm_client
    eff_schema = build_threshold_cognition_schema(can_open)
    clean_prev_want = _sanitize_cognition_text(char_prev.active_want, field_type="want") or character.baseline_psyche.default_want or "Assess the knock."
    clean_prev_plan = _sanitize_cognition_text(char_prev.active_plan, field_type="plan") or character.baseline_psyche.default_plan or "Listen through the door."

    used_fallback = False
    try:
        with telemetry_phase_scope("phase3_cognition", f"Threshold Cognition: {character.name}"):
            cog = await active_client.complete_structured(
                messages, CognitionBlock, profile=eff_profile, max_tokens=1024,
                temperature=0.7, required_properties=eff_schema.get("required"), json_schema=eff_schema,
            )
        processed = post_process_cognition_block(
            cog, character=character, previous_state=char_prev, active_location=context.active_location,
            resolved_loc_name=loc_label, clean_prev_want=clean_prev_want, clean_prev_plan=clean_prev_plan,
            choice_resolution=None, char_roll=context.pre_turn.character_rolls.get(character.id),
            travel_intent_enum=[], include_party_invite=False, eff_parties=list(context.active_parties or []),
            pre_turn=context.pre_turn,
        )
        processed.door_decision = clamp_door_decision_for_capability(processed.door_decision, can_open)
        processed.travel_intent = "default"
        processed.choice_compliance = None
        processed.choice_compliance_note = ""
        processed.party_invite_decision = None
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        logger.warning(
            "Threshold cognition failed for %s (%s). Falling back to heuristic: %s",
            character.name.replace("\r", " ").replace("\n", " "),
            character.id.replace("\r", " ").replace("\n", " "),
            type(exc).__name__,
        )
        processed = heuristic_threshold_cognition(
            character=character,
            previous_state=char_prev,
            pre_turn=context.pre_turn,
            can_open=can_open,
            location_label=loc_label,
            primary_target_id=eff_pov_id,
        )
        used_fallback = True

    if on_progress:
        await on_progress(
            Phase3ProgressEvent(
                event="phase3_agent_complete",
                dispatch_mode=dispatch_mode,
                character_id=entry.character_id,
                character_name=entry.character_name,
                role="threshold",
                cognition=processed,
                used_fallback=used_fallback,
                choice_compliance=None,
                choice_compliance_note="",
            )
        )
    return entry.character_id, processed
