"""Extracted Phase 5 character post-turn prompt assembly and invariant helpers."""

from __future__ import annotations

from collections.abc import Sequence

from app.engine.char_agent.inventory import resolve_roll_for_character
from app.engine.char_agent.matching import (
    normalize_mood_label,
    normalize_relational_event_targets,
    normalize_stance_updates,
)
from app.engine.parties import find_member_party
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    format_item_names,
)
from app.schemas.party import PartyRecord
from app.schemas.physical import (
    format_physical_state_prompt_value,
    is_physical_state_established,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.turn import CharacterAgentDelta, TurnNodeRecord
from app.schemas.world import LocationNode, NeighborLocationView


def _format_cognition_and_party_context(
    *,
    character: CharacterRecord,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    name_map: dict[str, str],
    eff_parties: Sequence[PartyRecord],
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[str, str, str]:
    is_speaker = completed_turn.actor_id == character.id
    char_cog = (
        (completed_turn.cognitions or {}).get(character.id)
        if hasattr(completed_turn, "cognitions") and completed_turn.cognitions
        else (completed_turn.cognition if is_speaker else None)
    )
    cognition_context = ""
    if char_cog and not char_cog.skipped:
        show_ti = (
            completed_turn.pre_turn.spatial_intent != "stay"
            or char_cog.travel_intent == "follow_player"
        )
        travel_line = (
            f"- Travel Intent (pre-prose hint; Narrative Prose takes precedence): {char_cog.travel_intent}\n"
            if show_ti
            else ""
        )
        invite_line = (
            f"- Party Invite Decision: {char_cog.party_invite_decision}\n"
            if char_cog.party_invite_decision
            else ""
        )
        cognition_context = (
            f"\n{character.name}'s Intra-Turn Cognition Impulse (at start of response):\n"
            f"- Feeling Impulse: {char_cog.feeling} "
            f"(tone={char_cog.feeling_tone}, intensity={char_cog.feeling_intensity}, "
            f"agency={char_cog.feeling_agency}, threat={char_cog.scene_threat}, coping={char_cog.scene_coping})\n"
            f"- Immediate Want: {char_cog.want}\n"
            f"- Planned Action: {char_cog.plan}\n"
            f"{travel_line}{invite_line}"
            f"*(Note: Anchor post-turn affect_tone and relational_events relative to Pre-Turn Baseline State below.)*\n"
        )

    char_party = find_member_party(eff_parties, character.id)
    if char_party is not None and char_party.location_id == active_location.id:
        if party_contains_controlled_actor(
            char_party.member_ids,
            persona_character_id=persona_character_id,
            active_pov_actor_id=primary_target_id,
        ):
            party_status_line = "- Party Membership: Currently in the player's traveling party.\n"
        else:
            leader_label = name_map.get(char_party.leader_id, char_party.leader_id)
            party_status_line = f"- Party Membership: Member of NPC party '{char_party.name or char_party.id}' (leader: {leader_label}).\n"
    else:
        party_status_line = "- Party Membership: Not in any party.\n"

    char_roll = resolve_roll_for_character(completed_turn.pre_turn, character.id)
    roll_str = ""
    if char_roll is not None:
        roll_str = f"Personal Mechanics Outcome for {character.name}: {char_roll.action_description} -> [{char_roll.outcome_tier}] ({char_roll.narrative_directive})\n"
    elif (
        completed_turn.pre_turn.resolved_roll is not None
        and completed_turn.pre_turn.resolved_roll.character_id in (None, character.id)
    ):
        r = completed_turn.pre_turn.resolved_roll
        roll_str = f"Mechanics Outcome: {r.action_description} -> [{r.outcome_tier}] ({r.narrative_directive})\n"
    return cognition_context, party_status_line, roll_str


def build_character_post_turn_user_prompt(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    neighbors: Sequence[NeighborLocationView],
    present_characters: Sequence[CharacterRecord],
    active_shards: Sequence,
    name_map: dict[str, str],
    affective_block: str,
    eff_parties: Sequence[PartyRecord],
    visible_user_msg: str,
    world_time_label: str | None,
    disruption_note: str | None,
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
) -> str:
    """Build the Phase 5 user prompt for a locally present character state agent."""
    is_speaker = completed_turn.actor_id == character.id
    co_present_str = "\n".join(
        f"- id='{c.id}': {c.name} ({c.tagline})"
        for c in present_characters
        if c.id != character.id
    ) or "None (only you and the player)"
    neighbor_str = "\n".join(
        f"- id='{n.destination.id}': {n.destination.name} (via {n.direction_label})"
        for n in neighbors
    ) or "None"
    existing_mem_str = "\n".join(
        f"- [id='{s.id}' | {s.origin}{f'/{s.significance}' if s.significance else ''}] {s.title}: {s.content}"
        for s in active_shards[-8:]
    ) or "None"
    eq_names = format_item_names(prev_state.equipped)
    inv_names = format_item_names(prev_state.inventory)
    equipped_str = ", ".join(eq_names) if eq_names else "None"
    inventory_str = ", ".join(inv_names) if inv_names else "None"

    speaker_name = name_map.get(completed_turn.actor_id, character.name)
    cognition_context, party_status_line, roll_str = _format_cognition_and_party_context(
        character=character,
        completed_turn=completed_turn,
        active_location=active_location,
        name_map=name_map,
        eff_parties=eff_parties,
        primary_target_id=primary_target_id,
        persona_character_id=persona_character_id,
    )

    starting_physical_str = (
        format_physical_state_prompt_value(
            prev_state.physical_stance, prev_state.physical_context
        )
        or "unspecified"
    )
    arc_obj_str = (
        prev_state.arc_objective.format_prompt_text()
        if prev_state.arc_objective is not None
        else "None"
    )
    world_time_line = (
        f"- Current In-World Time: {world_time_label}\n"
        if world_time_label and world_time_label.strip()
        else ""
    )
    disruption_line = (
        f"- OBJECTIVE DISRUPTION SIGNAL: {disruption_note} — actively evaluate whether "
        f"{character.name}'s Arc Objective must pivot ('set'), be refined ('refine'), or be abandoned ('abandon').\n"
        if disruption_note and disruption_note.strip()
        else ""
    )
    persona_line = (
        f"- Core Persona: {character.core_persona[:400]}\n"
        if character.core_persona and character.core_persona.strip()
        else ""
    )
    temperament_line = f"- Temperament: {character.baseline_psyche.temperament.archetype}\n"
    traits_line = (
        f"- Personality Traits: {', '.join(character.personality_traits)}\n"
        if character.personality_traits
        else ""
    )
    boundaries_line = (
        f"- Moral Code / Boundaries: {', '.join(character.moral_code)}\n"
        if character.moral_code
        else ""
    )
    quirks_line = (
        f"- Quirks & Flaws: {', '.join(character.quirks_flaws)}\n"
        if character.quirks_flaws
        else ""
    )
    return (
        f"Character Identity:\n"
        f"- Name: {character.name} (id='{character.id}')\n"
        f"- Tagline: {character.tagline}\n"
        f"{temperament_line}"
        f"{traits_line}"
        f"{boundaries_line}"
        f"{quirks_line}"
        f"{persona_line}"
        f"- Core Drive: {character.baseline_psyche.core_drive}\n"
        f"- Core Fear: {character.baseline_psyche.core_fear}\n"
        f"- Role This Turn: {'Primary Speaking Character' if is_speaker else 'Co-Present Witness in Scene'}\n\n"
        f"Pre-Turn Baseline State (Anchor post-turn updates here):\n"
        f"{world_time_line}"
        f"{affective_block}\n"
        f"- Pre-Turn Arc Objective: {arc_obj_str}\n"
        f"{disruption_line}"
        f"- Pre-Turn Want: {prev_state.active_want}\n"
        f"- Pre-Turn Starting Physical State: {starting_physical_str}\n"
        f"- Equipped / Worn: {equipped_str}\n"
        f"- Carried Inventory: {inventory_str}\n"
        f"{cognition_context}\n"
        f"Scene Roster & Spatial Context:\n"
        f"- Starting Location: {active_location.name} (id='{active_location.id}')\n"
        f"- Player Spatial Intent (pre-turn hint; judge actual movement from Narrative Prose): {completed_turn.pre_turn.spatial_intent}"
        f"{f' ({completed_turn.pre_turn.target_location_hint})' if completed_turn.pre_turn.target_location_hint else ''}\n"
        f"{party_status_line}"
        f"- Co-Present Characters:\n{co_present_str}\n"
        f"- Known Exits:\n{neighbor_str}\n\n"
        f"Existing Memories for {character.name} (do NOT duplicate; use supersedes_memory_id if refining ephemeral):\n"
        f"{existing_mem_str}\n\n"
        f"=== COMPLETED TURN EXCHANGE ===\n"
        f"{roll_str}"
        f"User Message:\n{visible_user_msg}\n\n"
        f"Narrative Prose (spoken/enacted primarily by {speaker_name}):\n{completed_turn.raw_prose}"
    )


def finalize_character_agent_delta(
    delta: CharacterAgentDelta,
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    persona_name: str | None,
    all_participants: Sequence[CharacterRecord],
    primary_target_id: str | None = None,
) -> CharacterAgentDelta:
    """Enforce mood, physical carry-forward, stance key, and memory ownership invariants."""
    delta.mood_label = normalize_mood_label(delta.mood_label, fallback=prev_state.mood_label)
    delta.physical_stance = normalize_physical_stance(delta.physical_stance)
    delta.physical_context = sanitize_physical_context(delta.physical_context)
    if (
        delta.physical_stance == "unspecified"
        and not delta.physical_context
        and is_physical_state_established(prev_state.physical_stance, prev_state.physical_context)
    ):
        delta.physical_stance = prev_state.physical_stance
        delta.physical_context = prev_state.physical_context
    delta.stance_updates = normalize_stance_updates(
        delta.stance_updates,
        self_id=character.id,
        self_name=character.name,
        persona_name=persona_name,
        known_characters=list(all_participants),
        primary_target_id=primary_target_id,
    )
    delta.relational_events = normalize_relational_event_targets(
        delta.relational_events,
        self_id=character.id,
        self_name=character.name,
        persona_name=persona_name,
        known_characters=list(all_participants),
        primary_target_id=primary_target_id,
    )
    if (
        getattr(prev_state, "autonomy_stance", "autonomous") == "cautious"
        and delta.location_transition == "move_to_neighbor"
    ):
        delta.location_transition = "stay_here"
        delta.target_location_id = None
    for mem in delta.new_memories:
        mem.character_id = character.id
    return delta
