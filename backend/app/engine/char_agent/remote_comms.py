"""Phase 5 remote_comms post-turn character agent, constrained prompt, and invariant lock."""

from __future__ import annotations

from collections.abc import Sequence
import inspect
import sys
from typing import Any

from app.config import ModelProfile, settings
from app.engine.affective_engine import ensure_snapshot_care_state, render_zone4_affective_block
from app.engine.char_agent.agent import heuristic_character_agent_delta
from app.engine.char_agent.matching import logger
from app.engine.char_agent.prompt_helpers import (
    _format_cognition_and_party_context,
    finalize_character_agent_delta,
)
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.mentions import DecomposedUserMessage, filter_user_message_for_character
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import PROMPT_KEY_CHARACTER_POST_TURN
from app.prompts.renderer import get_default_prompt, render_template
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    MemoryShard,
    format_item_names,
)
from app.schemas.party import PartyRecord
from app.schemas.turn import (
    CharacterAgentDelta,
    TurnNodeRecord,
    build_remote_character_agent_json_schema,
)
from app.schemas.world import LocationNode


def _resolve_active_llm_client() -> Any:
    for mod_name in ("app.engine.phase5_clerk", "app.engine.character_agent"):
        mod = sys.modules.get(mod_name)
        client = getattr(mod, "llm_client", None) if mod else None
        if client is not None and client is not llm_client:
            return client
    return llm_client


def _clean_recap_text(raw: str | None, max_len: int = 280) -> str:
    cleaned = " ".join((raw or "").strip().split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def _fallback_remote_recap(
    *,
    visible_user_msg: str,
    character_cog: CognitionBlock | None,
) -> str:
    msg_clean = _clean_recap_text(visible_user_msg.replace("\n", " "), max_len=140)
    plan_clean = ""
    if character_cog and not character_cog.skipped and character_cog.plan:
        first_line = character_cog.plan.splitlines()[0].lstrip("-*• ").strip()
        plan_clean = _clean_recap_text(first_line, max_len=110)
    if msg_clean and plan_clean:
        return f"Player contacted over comms ({msg_clean}); {plan_clean}"
    if msg_clean:
        return f"Exchanged remote comms regarding: {msg_clean}"
    if plan_clean:
        return f"Remote comms call: {plan_clean}"
    return "Exchanged brief remote comms with the player."


def build_remote_character_post_turn_user_prompt(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    location_label: str,
    all_participants: Sequence[CharacterRecord],
    active_shards: Sequence[MemoryShard],
    persona_name: str | None,
    visible_user_msg: str,
    eff_parties: Sequence[PartyRecord],
    campaign_elapsed_minutes: int,
    world_time_label: str | None = None,
    is_mixed_room: bool = False,
    remote_comms_medium: str = "",
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
) -> str:
    """Build an epistemically isolated Phase 5 user prompt for a remote_comms participant."""
    name_map = {c.id: c.name for c in all_participants}
    name_map[character.id] = character.name
    eff_primary = (primary_target_id or "").strip() or "user"
    prior_care = ensure_snapshot_care_state(
        prev_state,
        character.baseline_psyche,
        elapsed_minutes=campaign_elapsed_minutes,
        primary_target_id=eff_primary,
    )
    affective_block = render_zone4_affective_block(
        prior_care,
        character_name=character.name,
        persona_name=persona_name,
        character_name_map={},
        active_speaker_id=None,
        co_present_ids=set(),
        max_npc_edges=0,
        primary_target_id=eff_primary,
    )
    cognition_context, _party_status, _shared_roll_str = _format_cognition_and_party_context(
        character=character,
        completed_turn=completed_turn,
        active_location=active_location,
        name_map=name_map,
        eff_parties=eff_parties,
        persona_character_id=persona_character_id,
        primary_target_id=eff_primary,
    )
    own_roll = completed_turn.pre_turn.character_rolls.get(character.id)
    roll_str = (
        f"Personal Mechanics Outcome for {character.name}: {own_roll.action_description} "
        f"-> [{own_roll.outcome_tier}] ({own_roll.narrative_directive})\n"
        if own_roll is not None
        else ""
    )
    existing_mem_str = "\n".join(
        f"- [id='{s.id}' | {s.origin}{f'/{s.significance}' if s.significance else ''}] {s.title}: {s.content}"
        for s in list(active_shards)[-8:]
    ) or "- None recorded yet."
    arc_obj_str = (
        prev_state.arc_objective.format_prompt_text()
        if prev_state.arc_objective is not None
        else "None"
    )
    world_time_line = f"- Current In-World Time: {world_time_label}\n" if world_time_label else ""
    medium_suffix = f" via {remote_comms_medium.strip()}" if remote_comms_medium.strip() else " over remote comms"
    prose_block = (
        "Turn Narrative Prose: [withheld — the player was in an occupied room you cannot perceive; "
        "rely only on the transmission above and your own planned reply]"
        if is_mixed_room
        else f"Turn Narrative Prose (focus ONLY on what transpired on your comms line):\n{completed_turn.raw_prose}"
    )
    mixed_instruction = (
        "Extract `remote_comms_recap` as a crisp 1-2 sentence objective summary of ONLY what was "
        "discussed or agreed on this comms exchange (strictly ignore local room actions, props, or bystanders)."
        if is_mixed_room
        else "Optionally record a 1-sentence `remote_comms_recap` summarizing this comms exchange."
    )
    return (
        f"Character Identity:\n"
        f"- Name: {character.name} (id='{character.id}')\n"
        f"- Tagline: {character.tagline}\n"
        f"- Core Persona: {character.core_persona[:400]}\n"
        f"- Core Drive: {character.baseline_psyche.core_drive}\n"
        f"- Core Fear: {character.baseline_psyche.core_fear}\n"
        f"- Role This Turn: Remote Comms Contact (OFF-SITE at '{location_label}', communicating{medium_suffix})\n\n"
        f"Pre-Turn Baseline State:\n"
        f"{world_time_line}{affective_block}\n"
        f"- Pre-Turn Arc Objective: {arc_obj_str}\n"
        f"- Pre-Turn Want: {prev_state.active_want}\n"
        f"- Own Equipped / Inventory (off-site): "
        f"Equipped={', '.join(format_item_names(prev_state.equipped)) or 'None'} | "
        f"Inventory={', '.join(format_item_names(prev_state.inventory)) or 'None'}\n"
        f"{cognition_context}\n"
        f"Remote Comms Isolation Rules:\n"
        f"- You are OFF-SITE at '{location_label}'{medium_suffix}. Do NOT change inventory, equipment, physical stance, or location (`location_transition='stay_here'`).\n"
        f"- Only emit `relational_events` and `stance_updates` targeting 'user'.\n"
        f"- {mixed_instruction}\n\n"
        f"Existing Memories for {character.name}:\n{existing_mem_str}\n\n"
        f"=== COMPLETED COMMS EXCHANGE ===\n"
        f"{roll_str}"
        f"User Comms Transmission To {character.name}:\n{visible_user_msg}\n\n"
        f"{prose_block}"
    )


def _lock_remote_delta(
    delta: CharacterAgentDelta,
    *,
    prev_state: CharacterStateSnapshot,
    character: CharacterRecord,
    persona_name: str | None,
    all_participants: Sequence[CharacterRecord],
    is_mixed_room: bool,
    visible_user_msg: str,
    character_cog: CognitionBlock | None,
    primary_target_id: str | None = None,
) -> CharacterAgentDelta:
    eff_primary = (primary_target_id or "").strip() or "user"
    finalized = finalize_character_agent_delta(
        delta,
        character=character,
        prev_state=prev_state,
        persona_name=persona_name,
        all_participants=all_participants,
        primary_target_id=eff_primary,
    )
    user_stances = {
        k: v for k, v in finalized.stance_updates.items() if k in ("user", eff_primary)
    }
    user_rel_events = [
        ev
        for ev in finalized.relational_events
        if ev.target.strip().lower() in ("user", "player", eff_primary.lower())
        or (persona_name and ev.target.strip().lower() == persona_name.strip().lower())
    ]
    recap = _clean_recap_text(finalized.remote_comms_recap)
    if is_mixed_room and not recap:
        recap = _fallback_remote_recap(
            visible_user_msg=visible_user_msg,
            character_cog=character_cog,
        )
    return finalized.model_copy(
        update={
            "stance_updates": user_stances,
            "relational_events": user_rel_events,
            "items_equipped": [],
            "items_unequipped": [],
            "items_obtained": [],
            "items_removed": [],
            "items_consumed": [],
            "location_transition": "stay_here",
            "target_location_id": None,
            "physical_stance": prev_state.physical_stance,
            "physical_context": prev_state.physical_context,
            "persona_secrets_disclosed_to": {},
            "remote_comms_recap": recap or None,
        }
    )


def heuristic_remote_character_agent_delta(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    all_participants: Sequence[CharacterRecord],
    visible_user_msg: str,
    persona_name: str | None = None,
    extracted_memories_fn: Any = None,
    active_parties: Sequence[PartyRecord] | None = None,
    is_mixed_room: bool = False,
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
) -> CharacterAgentDelta:
    """Deterministic fallback post-turn delta for an off-site remote_comms participant."""
    scoped_turn = (
        completed_turn.model_copy(update={"raw_prose": ""})
        if is_mixed_room
        else completed_turn
    )
    raw = heuristic_character_agent_delta(
        character=character,
        prev_state=prev_state,
        completed_turn=scoped_turn,
        active_location=active_location,
        neighbors=[],
        present_characters=[character],
        extracted_memories_fn=extracted_memories_fn,
        user_message_override=visible_user_msg,
        active_parties=active_parties,
        primary_target_id=primary_target_id,
        persona_character_id=persona_character_id,
    )
    char_cog = (completed_turn.cognitions or {}).get(character.id)
    return _lock_remote_delta(
        raw,
        prev_state=prev_state,
        character=character,
        persona_name=persona_name,
        all_participants=all_participants,
        is_mixed_room=is_mixed_room,
        visible_user_msg=visible_user_msg,
        character_cog=char_cog,
        primary_target_id=primary_target_id,
    )


async def run_remote_character_post_turn_agent(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    location_label: str,
    all_participants: Sequence[CharacterRecord],
    active_shards: Sequence[MemoryShard],
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
    extracted_memories_fn: Any = None,
    persona_name: str | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    campaign_elapsed_minutes: int = 0,
    active_parties: Sequence[PartyRecord] | None = None,
    world_time_label: str | None = None,
    is_mixed_room: bool = False,
    remote_comms_medium: str = "",
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
) -> CharacterAgentDelta:
    """Execute Phase 5 Post-Turn Character State Agent for an off-site remote_comms participant."""
    clerk_prof = profile or settings.clerk_profile
    eff_parties = (
        list(active_parties)
        if active_parties is not None
        else list(completed_turn.world_snapshot.parties or [])
    )
    whisper = (
        decomposed_message.whispers_by_character_id.get(character.id)
        if decomposed_message is not None
        else None
    )
    visible_user_msg = (
        "\n".join(whisper.raw_lines)
        if whisper is not None and whisper.raw_lines
        else filter_user_message_for_character(
            completed_turn.user_message,
            target_character_id=character.id,
            campaign_characters=list(all_participants),
            present_character_ids=set(),
        )
    )
    system_prompt = render_template(
        prompt_template or get_default_prompt(PROMPT_KEY_CHARACTER_POST_TURN),
        character_name=character.name,
        character_id=character.id,
    )
    user_prompt = build_remote_character_post_turn_user_prompt(
        character=character,
        prev_state=prev_state,
        completed_turn=completed_turn,
        active_location=active_location,
        location_label=location_label,
        all_participants=all_participants,
        active_shards=active_shards,
        persona_name=persona_name,
        visible_user_msg=visible_user_msg,
        eff_parties=eff_parties,
        campaign_elapsed_minutes=campaign_elapsed_minutes,
        world_time_label=world_time_label,
        is_mixed_room=is_mixed_room,
        remote_comms_medium=remote_comms_medium,
        primary_target_id=primary_target_id,
        persona_character_id=persona_character_id,
    )
    active_client = _resolve_active_llm_client()
    remote_schema = build_remote_character_agent_json_schema()
    call_kwargs: dict[str, Any] = {"profile": clerk_prof, "temperature": 0.25}
    try:
        sig = inspect.signature(active_client.complete_structured)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if has_varkw or "json_schema" in sig.parameters:
            call_kwargs["json_schema"] = remote_schema
        if has_varkw or "required_properties" in sig.parameters:
            call_kwargs["required_properties"] = remote_schema.get("required")
    except (TypeError, ValueError):
        pass

    try:
        with telemetry_phase_scope("phase5_clerk", f"Remote Character Agent: {character.name}"):
            delta = await active_client.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                CharacterAgentDelta,
                **call_kwargs,
            )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        if not settings.allow_offline_fallback:
            raise
        logger.warning(
            "Remote Character Agent for '%s' failed (%s); falling back to heuristic delta.",
            character.name.replace("\r", " ").replace("\n", " "),
            type(exc).__name__,
        )
        return heuristic_remote_character_agent_delta(
            character=character,
            prev_state=prev_state,
            completed_turn=completed_turn,
            active_location=active_location,
            all_participants=all_participants,
            visible_user_msg=visible_user_msg,
            persona_name=persona_name,
            extracted_memories_fn=extracted_memories_fn,
            active_parties=eff_parties,
            is_mixed_room=is_mixed_room,
            primary_target_id=primary_target_id,
            persona_character_id=persona_character_id,
        )

    char_cog = (completed_turn.cognitions or {}).get(character.id)
    return _lock_remote_delta(
        delta,
        prev_state=prev_state,
        character=character,
        persona_name=persona_name,
        all_participants=all_participants,
        is_mixed_room=is_mixed_room,
        visible_user_msg=visible_user_msg,
        character_cog=char_cog,
        primary_target_id=primary_target_id,
    )
