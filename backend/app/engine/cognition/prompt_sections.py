"""Extracted Phase 3 cognition prompt-section and post-processing helpers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    ensure_snapshot_care_state,
)
from app.engine.cognition.heuristics import (
    PriorCognitionCue,
    compute_heuristic_party_invite_decision,
)
from app.engine.cognition.xml_parser import (
    _format_cognition_bullets,
    _sanitize_cognition_text,
)
from app.engine.mentions import DecomposedUserMessage
from app.engine.parties import resolve_character_travel_intent_enum
from app.engine.phase2_context import resolve_character_previous_state
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.party import PartyRecord
from app.schemas.turn import ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationNode, WorldRecord


def post_process_cognition_block(
    cog: CognitionBlock,
    *,
    character: CharacterRecord,
    previous_state: CharacterStateSnapshot,
    active_location: LocationNode,
    resolved_loc_name: str,
    clean_prev_want: str,
    clean_prev_plan: str,
    choice_resolution: ChoiceResolution | None,
    char_roll,
    travel_intent_enum: list[str] | tuple[str, ...] | None,
    include_party_invite: bool,
    eff_parties: Sequence[PartyRecord],
    pre_turn: PreTurnAnalysis,
) -> CognitionBlock:
    """Sanitize and normalize a structured CognitionBlock returned by Phase 3 LLM."""
    from app.engine.choices import coerce_choice_compliance

    cog.recall = _sanitize_cognition_text(
        cog.recall,
        field_type="recall",
        location_id=active_location.id,
        location_name=resolved_loc_name,
    )
    cog.recall = _format_cognition_bullets(cog.recall, max_bullets=3, max_words_per_bullet=12)

    cog.want = _sanitize_cognition_text(
        cog.want,
        field_type="want",
        location_id=active_location.id,
        location_name=resolved_loc_name,
    )
    if not cog.want:
        cog.want = clean_prev_want

    cog.plan = _sanitize_cognition_text(
        cog.plan,
        field_type="plan",
        location_id=active_location.id,
        location_name=resolved_loc_name,
    )
    if not cog.plan:
        cog.plan = clean_prev_plan
    cog.plan = _format_cognition_bullets(cog.plan, max_bullets=3, max_words_per_bullet=25)

    val_match = re.search(r"valence:\s*([+-]?\d+(?:\.\d+)?)", cog.feeling, flags=re.I)
    ar_match = re.search(r"arousal:\s*([+-]?\d+(?:\.\d+)?)", cog.feeling, flags=re.I)
    if val_match and cog.valence == 0.0:
        try:
            cog.valence = max(-1.0, min(1.0, float(val_match.group(1))))
        except ValueError:
            pass
    if ar_match and cog.arousal == 0.5:
        try:
            cog.arousal = max(0.0, min(1.0, float(ar_match.group(1))))
        except ValueError:
            pass
    cog.feeling = re.sub(r"\s*\(Valence:.*?\)", "", cog.feeling, flags=re.I).strip()
    cog.feeling = re.sub(r"^(?:<feeling[^>]*>|feeling>|\[feeling\])\s*", "", cog.feeling, flags=re.I)
    cog.feeling = re.sub(r"</feeling>$", "", cog.feeling, flags=re.I).strip()

    if not cog.feeling or cog.feeling.strip().lower() in ("neutral", "calibrating..."):
        cog.feeling = previous_state.mood_label or "Observant and measured."

    if choice_resolution:
        cog = coerce_choice_compliance(cog, choice_resolution, previous_state)

    if char_roll and not cog.roll_outcome_tier:
        cog.roll_outcome_tier = char_roll.outcome_tier

    if not travel_intent_enum or cog.travel_intent not in travel_intent_enum:
        cog.travel_intent = "default"

    if not include_party_invite:
        cog.party_invite_decision = None
    elif cog.party_invite_decision not in ("accept", "refuse"):
        cog.party_invite_decision = compute_heuristic_party_invite_decision(
            character=character,
            previous_state=previous_state,
            pre_turn=pre_turn,
            active_parties=eff_parties,
            active_location_id=active_location.id,
        )

    cog.skipped = False
    return cog


def compute_eligible_excuse_party_ids(
    *,
    active_parties: Sequence[PartyRecord] | None,
    active_location_id: str,
    char_lookup: dict[str, CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    branch_turns,
    pre_turn: PreTurnAnalysis,
    world: WorldRecord,
    world_timestamp: str,
    non_secret_reachable_location_ids: set[str] | None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> set[str]:
    """Identify NPC-only parties whose leader is eligible for excuse_self departure."""
    eligible: set[str] = set()
    if pre_turn.spatial_intent != "stay":
        return eligible
    valid_loc_ids = {loc.id for loc in world.locations}
    for p in active_parties or ():
        if (
            party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or p.location_id != active_location_id
        ):
            continue
        leader_char = char_lookup.get(p.leader_id)
        if leader_char is None:
            continue
        leader_state = all_character_states.get(p.leader_id) or resolve_character_previous_state(
            branch_turns, leader_char, active_location_id
        )
        leader_allowed = resolve_character_travel_intent_enum(
            p.leader_id,
            active_parties or (),
            active_location_id,
            player_moving=False,
            is_narrator=False,
            pre_turn=pre_turn,
            choice_resolution=pre_turn.choice_resolutions.get(p.leader_id),
            character_state=leader_state,
            world_timestamp=world_timestamp,
            world_edges=world.edges,
            valid_location_ids=valid_loc_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        if leader_allowed and "excuse_self" in leader_allowed:
            eligible.add(p.id)
    return eligible


def reorder_excuse_dispatch_characters(
    ordered_characters: list[CharacterRecord],
    *,
    active_parties: Sequence[PartyRecord] | None,
    eligible_excuse_party_ids: set[str],
    choice_target_ids: set[str],
) -> list[CharacterRecord]:
    """Ensure NPC party leaders run before followers in sequential mode when excuse-eligible."""
    if not eligible_excuse_party_ids:
        return ordered_characters
    char_list = list(ordered_characters)
    for p in active_parties or ():
        if p.id not in eligible_excuse_party_ids:
            continue
        lid = p.leader_id
        leader_idx = next((idx for idx, c in enumerate(char_list) if c.id == lid), None)
        if leader_idx is None:
            continue
        follower_indices = [
            idx
            for idx, c in enumerate(char_list)
            if c.id in p.member_ids and c.id != lid and c.id not in choice_target_ids
        ]
        if follower_indices and min(follower_indices) < leader_idx:
            leader_obj = char_list.pop(leader_idx)
            char_list.insert(min(follower_indices), leader_obj)
    return char_list


def render_prior_cues_section(prior_cues: Sequence[PriorCognitionCue] | None) -> str:
    """Render observable co-present character cues for sequential Phase 3 without roll/meta leaks."""
    if not prior_cues:
        return ""
    cue_lines: list[str] = []
    for c in prior_cues:
        dep_note = " [Departing: excusing themselves to leave]" if c.travel_intent == "excuse_self" else ""
        cue_lines.append(
            f"  - {c.character_name}: Outward manner: '{c.feeling_summary}'. "
            f"Aim: '{c.want_summary}'. Action: '{c.observable_action_hint}'.{dep_note}"
        )
    return (
        "\nObservable Co-Present Character Actions & Postures this turn:\n"
        + "\n".join(cue_lines)
        + "\n*(Note: You observe their outward behavior and stance, not their private subconscious memories.)*\n"
    )


def render_cautious_autonomy_guardrail(previous_state: CharacterStateSnapshot | None) -> str:
    """Return guardrail directive when a handed-over actor runs in cautious hold-position stance."""
    if getattr(previous_state, "autonomy_stance", "autonomous") != "cautious":
        return ""
    return (
        "\n<autonomy_guardrail>\n"
        "You are in Hold Position / Cautious autonomy stance (former POV protagonist): "
        "respond in character while staying put at your current location, avoiding unilateral departures, "
        "reckless escalations, or major life-altering promises.\n"
        "</autonomy_guardrail>"
    )


def has_other_character_whispers(
    decomp: DecomposedUserMessage | None,
    character_id: str,
) -> bool:
    """Return True when the turn contains non-empty whispers directed at any other character."""
    if decomp is None:
        return False
    return any(
        w.character_id != character_id and bool(w.sensory_parts or w.speech_parts)
        for w in (*decomp.whispers, *decomp.remote_whispers)
    )


def resolve_phase3_pov_context(context: Any) -> tuple[str | None, str | None, str | None]:
    """Return `(eff_pov_id, eff_ctrl_persona_id, eff_player_label)` from a TurnContextBundle."""
    eff_pov_id = (
        getattr(context, "active_pov_actor_id", None)
        or getattr(getattr(context, "leaf_turn", None), "pov_actor_id", None)
        or getattr(context, "persona_character_id", None)
    )
    raw_persona_char_id = getattr(context, "persona_character_id", None)
    eff_ctrl_persona_id = (
        raw_persona_char_id
        if (not eff_pov_id or (raw_persona_char_id is not None and eff_pov_id == raw_persona_char_id))
        else None
    )
    pov_rec = getattr(context, "pov_actor_record", None)
    p_snap = getattr(context, "persona_snapshot", None)
    eff_player_label = (
        (pov_rec.name.strip() if pov_rec is not None and pov_rec.name and pov_rec.name.strip() else None)
        or ((getattr(context, "character_name_map", None) or {}).get(eff_pov_id) if eff_pov_id else None)
        or (
            p_snap.name.strip()
            if (
                p_snap is not None
                and p_snap.name
                and p_snap.name.strip()
                and (not eff_pov_id or eff_pov_id == raw_persona_char_id)
            )
            else None
        )
    )
    return eff_pov_id, eff_ctrl_persona_id, eff_player_label


def build_prior_cognition_cue_from_result(
    *,
    char: CharacterRecord,
    char_prev: CharacterStateSnapshot,
    cog: CognitionBlock,
    char_w,
    pre_turn: PreTurnAnalysis,
    elapsed_minutes: int,
    primary_target_id: str | None = None,
) -> PriorCognitionCue:
    """Build an outward-facing PriorCognitionCue for sequential Phase 3 dispatch without private leaks."""
    first_plan_action = cog.plan.splitlines()[0] if cog.plan else "observing"
    first_plan_action = re.sub(r"^[-*•\d.)\s]+", "", first_plan_action).strip()

    c_roll = pre_turn.character_rolls.get(char.id)
    c_tier = c_roll.outcome_tier if c_roll else None

    has_private_whisper = bool(char_w and (char_w.sensory_parts or char_w.speech_parts))
    cue_base_care = ensure_snapshot_care_state(
        char_prev,
        char.baseline_psyche,
        elapsed_minutes=elapsed_minutes,
        primary_target_id=(primary_target_id or "").strip() or "user",
    )
    cue_preview = compute_provisional_cognition_preview(
        cue_base_care,
        cog.to_feeling_impulse(),
        roll_outcome=c_tier,
        composure_resilience=char.baseline_psyche.temperament.composure_resilience,
    )
    return PriorCognitionCue(
        character_id=char.id,
        character_name=char.name,
        feeling_summary="Alert, assessing scene" if has_private_whisper else cue_preview.outward_demeanor,
        want_summary="Respond to immediate developments" if has_private_whisper else cog.want,
        observable_action_hint="Reacting quietly to the moment" if has_private_whisper else first_plan_action,
        travel_intent=getattr(cog, "travel_intent", "default"),
    )


def render_known_player_facts_section(
    *,
    character_name: str,
    known_persona: Any,
    player_phys_text: str,
) -> str:
    """Render epistemically verified known player facts and gear without item directives."""
    if known_persona is not None:
        lines: list[str] = [f"Player Character ({known_persona.name}):"]
        if known_persona.physical_appearance:
            lines.append(f"- Appearance: {known_persona.physical_appearance}")
        if player_phys_text:
            lines.append(f"- Starting Physical State: {player_phys_text}")
        if known_persona.revealed_age:
            lines.append(f"- Known Age: {known_persona.revealed_age}")
        if known_persona.visible_equipped:
            eq_names = [f"{it.name}{' (' + it.note + ')' if it.note else ''}" for it in known_persona.visible_equipped]
            lines.append(f"- Visible Garments/Gear: {', '.join(eq_names)}")
        if known_persona.known_inventory:
            inv_names = [f"{it.name}{' (' + it.note + ')' if it.note else ''}" for it in known_persona.known_inventory]
            lines.append(f"- Known Carried Items: {', '.join(inv_names)}")
        if known_persona.known_lore:
            for lore_item in known_persona.known_lore:
                lines.append(f"- Known Player Background: [{lore_item.title}] {lore_item.content}")
        return (
            f"Known Player Facts & Secrets (epistemically verified for {character_name}):\n"
            + "\n".join(lines)
            + "\n\n"
        )
    if player_phys_text:
        return (
            f"Known Player Facts & Secrets (epistemically verified for {character_name}):\n"
            f"Player Character (Player):\n"
            f"- Starting Physical State: {player_phys_text}\n\n"
        )
    return ""
