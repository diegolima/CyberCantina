"""Phase 4: Narrative Prose Generation & Streaming."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import inspect
import logging
import re
import sys
from typing import Any

from app.config import settings
from app.engine.llm_client import (
    ContentFilterBlockedError,
    EmptyTruncatedOutputError,
    compute_four_zone_cache_breakpoints,
    llm_client,
)
from app.engine.telemetry import telemetry_phase_scope
from app.engine.phase3_cognition import parse_cognition_xml, strip_xml_tag_blocks
from app.engine.mentions import DecomposedUserMessage
from app.schemas.auth import ModelProfile
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.turn import PreTurnAnalysis, RecalledMemoryItem
from app.schemas.world import LocationNode, NeighborLocationView

logger = logging.getLogger(__name__)


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def _build_offline_narrator_prose(
    *,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    narrative_mode: str | None,
    narrator_directive: str | None,
) -> str:
    env_tags_str = (
        ", ".join(active_location.environmental_tags)
        if active_location.environmental_tags
        else "ambient atmospheric hum"
    )
    exit_desc = (
        f"To the {neighbors[0].direction_label.lower()}, a passage leads toward {neighbors[0].destination.name}."
        if neighbors
        else "No open corridors are immediately prominent."
    )
    if narrative_mode == "describe":
        lore_note = (
            f" Archival records mark: '{recalled_items[0].title}'."
            if recalled_items
            else ""
        )
        visible_props = [
            p.name
            for p in (getattr(active_location, "props", None) or [])
            if not p.is_hidden
        ]
        prop_hint = (
            f" Nearby, {', '.join(visible_props)} catches the light."
            if visible_props
            else ""
        )
        return (
            f"*{active_location.name} rests in quiet stasis beneath muted lighting. {active_location.description} "
            f"Sensory markers: {env_tags_str}.{prop_hint}{lore_note} {exit_desc}*"
        )
    if narrative_mode == "advance":
        return (
            f"*Minutes elapse steadily across {active_location.name}. The ambient cooling cycle completes with a soft pneumatic click. "
            f"Condensation trickles down exposed conduits, and the low drone of distant power conduits rises and falls.*"
        )
    if narrative_mode == "complication":
        comp_detail = narrator_directive or "An electrical relay pops from an overhead conduit housing"
        return (
            f"*{active_location.name}: {comp_detail}. A burst of pale blue sparks arcs across the metal framework, "
            f"tripping an auxiliary breaker. A low warning chime pulses three times through the ventilation.*"
        )
    directive_note = narrator_directive or "The environment remains indifferent"
    return (
        f"*{active_location.name}: {directive_note}. {active_location.description} "
        f"Current surroundings: {env_tags_str}.*"
    )


def _format_offline_threshold_suffix(
    threshold_characters: list[CharacterRecord] | None,
    established_cognitions: dict[str, CognitionBlock] | None,
    pre_turn: PreTurnAnalysis,
) -> str:
    t_chars = list(threshold_characters or [])
    if not t_chars and pre_turn.threshold_target_location_id:
        return "\n\n*You rap sharply against the locked barrier, but only hollow stillness answers from the empty room beyond.*"
    if not t_chars:
        return ""
    cogs = established_cognitions or {}
    active_parts: list[str] = []
    silent_count = 0
    for tc in t_chars:
        cog = cogs.get(tc.id)
        dec = getattr(cog, "door_decision", None) if cog else "talk_through_door"
        if dec == "ignore_silent":
            silent_count += 1
        elif dec == "unlock_door":
            active_parts.append(f"*The bolt slides clear from inside as {tc.name} unlocks the door and pulls it wide.*\n\n\"{tc.name}: Come on in.\"")
        elif dec == "admit_once":
            active_parts.append(f"*{tc.name} cracks the door just wide enough to wave you inside before the latch clicks shut behind you.*\n\n\"{tc.name}: Inside, quick.\"")
        elif dec == "step_out":
            active_parts.append(f"*{tc.name} slips out through the doorway to face you, pulling the locked door shut behind them.*\n\n\"{tc.name}: Let's talk out here.\"")
        else:
            active_parts.append(f"*Through the closed barrier, {tc.name}'s muffled voice answers.*\n\n\"{tc.name}: Who is it? Speak up.\"")
    if not active_parts and silent_count > 0:
        return "\n\n*No sound or answer stirs from behind the locked door.*"
    return "\n\n" + "\n\n".join(active_parts) if active_parts else ""


def _build_offline_solo_prose(
    *,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    threshold_characters: list[CharacterRecord] | None = None,
    established_cognitions: dict[str, CognitionBlock] | None = None,
) -> str:
    remote_chars = list(remote_comms_characters or [])
    medium_lbl = remote_comms_medium.strip() or "comms"
    remote_suffix = (
        f"\n\n*Static breaks softly over your {medium_lbl} link as {remote_chars[0].name} responds from off-site.*\n\n"
        f"\"{remote_chars[0].name}: I copy you from across the district. Keep your head down.\""
        if remote_chars
        else ""
    )
    remote_suffix += _format_offline_threshold_suffix(
        threshold_characters, established_cognitions, pre_turn
    )
    target_exit = neighbors[0] if neighbors else None
    if pre_turn.spatial_intent in ("move_known", "connect_existing") and pre_turn.target_location_hint:
        return (
            f"*You move out alone through the passage toward {pre_turn.target_location_hint}, "
            f"leaving {active_location.name} behind in quiet solitude.*{remote_suffix}"
        )
    if pre_turn.spatial_intent == "explore_new":
        return (
            f"*You push forward past the far threshold of {active_location.name} alone, "
            f"your footsteps echoing off the empty structure ahead.*{remote_suffix}"
        )
    if pre_turn.is_search_action and pre_turn.resolved_roll is not None:
        roll = pre_turn.resolved_roll
        tier = roll.outcome_tier
        roll_tag = f"[{tier}: rolled {roll.total} vs DC {roll.difficulty_class}]"
        if tier in ("Clean Success", "Critical Success"):
            return (
                f"*Inside {active_location.name}, you methodically sweep the room {roll_tag}, "
                f"checking every seam, alcove, and surface.*{remote_suffix}"
            )
        return (
            f"*Inside {active_location.name}, you comb through the surroundings {roll_tag}, "
            f"but turn up nothing out of the ordinary.*{remote_suffix}"
        )
    if pre_turn.resolved_roll is not None:
        roll = pre_turn.resolved_roll
        tier = roll.outcome_tier
        roll_tag = f"[{tier}: rolled {roll.total} vs DC {roll.difficulty_class}]"
        if tier == "Critical Success":
            return (
                f"*Inside empty {active_location.name}, your solo attempt succeeds brilliantly {roll_tag}, "
                f"yielding full clarity and decisive leverage without a soul around to witness it.*{remote_suffix}"
            )
        if tier == "Clean Success":
            return (
                f"*Inside empty {active_location.name}, your effort works cleanly as intended {roll_tag}.*{remote_suffix}"
            )
        if tier == "Simple Failure":
            return (
                f"*Inside empty {active_location.name}, the attempt falls short {roll_tag}, "
                f"leaving the mechanism undisturbed and the silence unbroken.*{remote_suffix}"
            )
        if tier == "Failure with Consequences":
            return (
                f"*Inside empty {active_location.name}, the attempt misfires with audible friction {roll_tag}, "
                f"creating fresh complications in the room.*{remote_suffix}"
            )
        return (
            f"*Inside empty {active_location.name}, the attempt backfires sharply {roll_tag}, "
            f"setting off immediate hazards across the solitude of the space.*{remote_suffix}"
        )
    exit_note = (
        f" Ahead, an open route leads toward {target_exit.destination.name}."
        if target_exit
        else ""
    )
    mem_note = (
        f" Something here recalls '{recalled_items[0].title}'."
        if recalled_items
        else ""
    )
    return (
        f"*Alone inside {active_location.name}, ambient details hold steady in the empty space."
        f"{exit_note}{mem_note}*{remote_suffix}"
    )


def build_offline_simulated_prose(
    *,
    user_message: str,
    character: CharacterRecord | None,
    previous_state: CharacterStateSnapshot | None,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    present_characters: list[CharacterRecord] | None = None,
    all_character_states: dict[str, CharacterStateSnapshot] | None = None,
    is_narrator: bool = False,
    is_solo: bool = False,
    narrative_mode: str | None = None,
    narrator_directive: str | None = None,
    established_cognition: CognitionBlock | None = None,
    established_cognitions: dict[str, CognitionBlock] | None = None,
    include_cognition: bool = False,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    threshold_characters: list[CharacterRecord] | None = None,
) -> str:
    """Construct offline simulated narrative prose (or legacy cognition+prose)."""
    if is_narrator:
        return _build_offline_narrator_prose(
            active_location=active_location, neighbors=neighbors, recalled_items=recalled_items,
            narrative_mode=narrative_mode, narrator_directive=narrator_directive,
        )
    if is_solo or character is None or previous_state is None:
        return _build_offline_solo_prose(
            active_location=active_location, neighbors=neighbors, recalled_items=recalled_items,
            pre_turn=pre_turn, remote_comms_characters=remote_comms_characters,
            remote_comms_medium=remote_comms_medium, threshold_characters=threshold_characters,
            established_cognitions=established_cognitions,
        )

    # Narrative dialogue and action for the active character
    target_exit = neighbors[0] if neighbors else None
    cogs_lookup = established_cognitions or {}
    actor_cog = cogs_lookup.get(character.id) or established_cognition
    excusing_chars = [
        ch
        for ch in (present_characters or [character])
        if (
            (c_item := cogs_lookup.get(ch.id) or (established_cognition if ch.id == character.id else None))
            is not None
            and not c_item.skipped
            and getattr(c_item, "travel_intent", "default") == "excuse_self"
        )
    ]

    if pre_turn.party_action is not None:
        pa = pre_turn.party_action
        if pa.kind == "invite":
            actor_cog = cogs_lookup.get(character.id) or established_cognition
            dec = actor_cog.party_invite_decision if actor_cog else "refuse"
            if dec == "accept":
                action_prose = (
                    f"*{character.name} weighs the offer in {active_location.name} before giving a sharp, decisive nod.*\n\n"
                    f"\"Alright. Watch my blind spots and I'll watch yours—let's move together.\""
                )
            else:
                action_prose = (
                    f"*{character.name} holds ground inside {active_location.name}, shaking their head slowly.*\n\n"
                    f"\"No. I have my own priorities here, and I'm not signing on with you right now.\""
                )
        elif pa.kind == "leave":
            action_prose = (
                f"*{character.name} steps back in {active_location.name}, taking in your decision to split off.*\n\n"
                f"\"Fair enough. Go your own way—just don't expect me waiting at your heels.\""
            )
        elif pa.kind == "kick":
            action_prose = (
                f"*{character.name}'s jaw tightens in {active_location.name} at the dismissal, shoulders squaring deliberately.*\n\n"
                f"\"Understood. Consider the arrangement terminated.\""
            )
        else:
            action_prose = (
                f"*{character.name} exhales slowly across {active_location.name} as the party disperses.*\n\n"
                f"\"Then we're done traveling together. Watch yourself out there.\""
            )
    elif pre_turn.spatial_intent == "stay" and excusing_chars:
        primary_excuse = excusing_chars[0]
        if primary_excuse.id == character.id:
            action_prose = (
                f"*{character.name} checks the time in {active_location.name} and gives an apologetic nod.*\n\n"
                f"\"I'm already running late for my appointment—I have to excuse myself and head out now.\""
            )
        else:
            action_prose = (
                f"*{primary_excuse.name} checks the time in {active_location.name}, excuses themselves urgently, "
                f"and steps out while {character.name} watches them go.*"
            )
    elif pre_turn.spatial_intent in ("move_known", "connect_existing") and pre_turn.target_location_hint:
        actor_cog = cogs_lookup.get(character.id) or established_cognition
        if actor_cog and actor_cog.travel_intent == "stay_behind":
            action_prose = (
                f"*{character.name} remains planted inside {active_location.name} as you head toward {pre_turn.target_location_hint}.*\n\n"
                f"\"I'm holding my ground right here. Come back when you're finished.\""
            )
        else:
            action_prose = (
                f"*{character.name} gives a curt nod toward {pre_turn.target_location_hint}, "
                f"checking the sightlines of {active_location.name} before moving.*\n\n"
                f"\"Come on, then. Let's not linger out in the open where every sensor in the sector can log us.\""
            )
    elif pre_turn.spatial_intent == "explore_new":
        action_prose = (
            f"*{character.name}'s eyes narrow as she steps forward beside you, the micro-servos in her "
            f"forearm clicking into readiness as the unmapped threshold opens ahead.*\n\n"
            f"\"Stay behind my left shoulder. Nobody's cleared this section in months.\""
        )
    elif pre_turn.character_rolls.get(character.id) is not None or pre_turn.resolved_roll is not None:
        roll = pre_turn.character_rolls.get(character.id) or pre_turn.resolved_roll
        assert roll is not None
        tier = roll.outcome_tier
        roll_tag = f"[{tier}: rolled {roll.total} vs DC {roll.difficulty_class}]"

        if tier == "Critical Success":
            action_prose = (
                f"*{character.name} executes the maneuver flawlessly inside {active_location.name} {roll_tag}, "
                f"turning an ambitious play into an overwhelming breakthrough.*\n\n"
                f"\"Flawless execution. We didn't just pull it off—we bought ourselves total leverage. Move before they catch on.\""
            )
        elif tier == "Clean Success":
            action_prose = (
                f"*{character.name} watches the maneuver succeed cleanly inside {active_location.name} {roll_tag}, "
                f"a measured nod of approval crossing her face.*\n\n"
                f"\"Clean work. It went down exactly as planned. Let's keep this momentum going.\""
            )
        elif tier == "Simple Failure":
            action_prose = (
                f"*{character.name} pauses as the attempt falls flat inside {active_location.name} {roll_tag}, "
                f"the mechanism or target remaining completely unmoved.*\n\n"
                f"\"Didn't take. Nothing broke and nobody heard us, but that angle is dead. Let's rethink our approach.\""
            )
        elif tier == "Failure with Consequences":
            action_prose = (
                f"*{character.name} stiffens as the attempt goes sideways inside {active_location.name} {roll_tag}, "
                f"drawing unwanted friction and resistance.*\n\n"
                f"\"Messy. That didn't go through and it cost us our footing. Heads up—we have complications to manage.\""
            )
        else:  # Critical Failure
            action_prose = (
                f"*{character.name} recoils in alarm as the action catastrophically backfires inside {active_location.name} {roll_tag}, "
                f"an immediate crisis detonating into the room.*\n\n"
                f"\"Look out! That completely unraveled—everything's blowing back on us! Move, now!\""
            )
    else:
        exit_mention = (
            f" then glances briefly toward the passage to {target_exit.destination.name},"
            if target_exit
            else ""
        )
        mem_cue = (
            f" *A flicker of recognition passes through her eyes—echoing '{recalled_items[0].title}'.* "
            if recalled_items
            else " "
        )
        action_prose = (
            f"*Inside {active_location.name}, {character.name} studies your face,{exit_mention} "
            f"before leaning an elbow against the counter.*\n\n"
            f"\"I hear what you're saying, even the part you're trying not to say out loud.\"{mem_cue}"
            f"\"So tell me straight—what's our move from here?\""
        )

    # If co-present characters exist, add subtle room reaction
    if present_characters and len(present_characters) > 1:
        other_chars = [c for c in present_characters if c.id != character.id]
        if other_chars:
            oc = other_chars[0]
            action_prose += f"\n\n*{oc.name} watches silently from near the entryway, arms crossed in quiet vigilance.*"

    if remote_comms_characters:
        medium_lbl = remote_comms_medium.strip() or "comms"
        rc_names = ", ".join(c.name for c in remote_comms_characters)
        action_prose += (
            f"\n\n*Over the {medium_lbl} channel ({rc_names}), a clipped reply crackles across the line from off-site.*"
        )

    if include_cognition:
        # Legacy compatibility format: wrap with <cognition> using categorical CARE attributes
        eff_cog = (
            established_cognition
            or (established_cognitions or {}).get(character.id)
        )
        if eff_cog:
            imp = eff_cog.to_feeling_impulse()
            return (
                f"<cognition>\n"
                f"  <recall>\n{eff_cog.recall}\n  </recall>\n"
                f"  <feeling tone=\"{imp.tone}\" intensity=\"{imp.intensity}\" agency=\"{imp.agency}\" threat=\"{imp.threat}\" coping=\"{imp.coping}\">{eff_cog.feeling}</feeling>\n"
                f"  <want>{eff_cog.want}</want>\n"
                f"  <plan>\n{eff_cog.plan}\n  </plan>\n"
                f"</cognition>\n"
                f"{action_prose}"
            )
        bullet_parsed = "- Holding onto the current thread."
        return (
            f"<cognition>\n"
            f"  <recall>\n{bullet_parsed}\n  </recall>\n"
            f"  <feeling tone=\"neutral\" intensity=\"moderate\" agency=\"steady\" threat=\"none\" coping=\"adequate\">{previous_state.mood_label}</feeling>\n"
            f"  <want>{previous_state.active_want}</want>\n"
            f"  <plan>\n- Address player.\n  </plan>\n"
            f"</cognition>\n"
            f"{action_prose}"
        )

    return action_prose + _format_offline_threshold_suffix(
        threshold_characters, established_cognitions, pre_turn
    )


def _build_phase4_stream_kwargs(
    effective_client: Any,
    actor_prof: ModelProfile,
    cache_breakpoints: list[int] | None,
) -> dict[str, Any]:
    stream_kwargs: dict[str, Any] = {
        "profile": actor_prof,
        "disable_reasoning": True,
    }
    try:
        sig = inspect.signature(effective_client.stream_chat)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD
            for p in sig.parameters.values()
        )
        if cache_breakpoints and (has_varkw or "cache_breakpoints" in sig.parameters):
            stream_kwargs["cache_breakpoints"] = cache_breakpoints
        if has_varkw or "apply_samplers" in sig.parameters:
            stream_kwargs["apply_samplers"] = True
    except (ValueError, TypeError):
        pass
    return stream_kwargs


def _resolve_initial_primary_cognition(
    *,
    character: CharacterRecord | None,
    previous_state: CharacterStateSnapshot | None,
    active_location: LocationNode,
    established_cognitions: dict[str, CognitionBlock] | None,
    pregenerated_cognition: CognitionBlock | None,
    narrator_directive: str | None,
    is_sentinel_scene: bool,
) -> tuple[dict[str, CognitionBlock], bool, CognitionBlock]:
    has_char = character is not None and previous_state is not None
    cogs_map = established_cognitions or (
        {character.id: pregenerated_cognition}
        if character is not None and pregenerated_cognition is not None and not is_sentinel_scene
        else {}
    )
    is_legacy_single_pass = (
        not is_sentinel_scene
        and has_char
        and pregenerated_cognition is None
        and not bool(established_cognitions)
    )
    primary_cognition = (
        cogs_map[character.id]
        if not is_sentinel_scene and character is not None and character.id in cogs_map
        else (
            pregenerated_cognition
            if pregenerated_cognition is not None and not is_sentinel_scene
            else CognitionBlock(
                recall=f"Observing {active_location.name}",
                feeling=(
                    "Objective / Detached"
                    if (is_sentinel_scene or not has_char)
                    else previous_state.mood_label  # type: ignore[union-attr]
                ),
                valence=0.0 if (is_sentinel_scene or not has_char) else previous_state.valence,  # type: ignore[union-attr]
                arousal=0.0 if (is_sentinel_scene or not has_char) else previous_state.arousal,  # type: ignore[union-attr]
                want="Depict environment neutrally" if (is_sentinel_scene or not has_char) else previous_state.active_want,  # type: ignore[union-attr]
                plan=narrator_directive or "Describe scene" if (is_sentinel_scene or not has_char) else previous_state.active_plan,  # type: ignore[union-attr]
                skipped=is_sentinel_scene or not has_char or is_legacy_single_pass,
            )
        )
    )
    return cogs_map, is_legacy_single_pass, primary_cognition


async def stream_phase4_prose(
    *,
    messages: list[dict[str, str]],
    user_message: str,
    character: CharacterRecord | None,
    previous_state: CharacterStateSnapshot | None,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    present_characters: list[CharacterRecord] | None = None,
    all_character_states: dict[str, CharacterStateSnapshot] | None = None,
    established_cognitions: dict[str, CognitionBlock] | None = None,
    profile: ModelProfile | None = None,
    is_narrator: bool = False,
    is_solo: bool = False,
    narrative_mode: str | None = None,
    narrator_directive: str | None = None,
    pregenerated_cognition: CognitionBlock | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    threshold_characters: list[CharacterRecord] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream Phase 4 Narrative Prose generation with leading-tag guard and fallback."""
    actor_prof = profile or settings.actor_profile
    is_sentinel_scene = is_narrator or is_solo
    cogs_map, is_legacy_single_pass, primary_cognition = _resolve_initial_primary_cognition(
        character=character,
        previous_state=previous_state,
        active_location=active_location,
        established_cognitions=established_cognitions,
        pregenerated_cognition=pregenerated_cognition,
        narrator_directive=narrator_directive,
        is_sentinel_scene=is_sentinel_scene,
    )

    if not is_legacy_single_pass:
        yield {
            "event": "cognition_complete",
            "data": primary_cognition.model_dump(),
        }

    p3_mod = sys.modules.get("app.engine.phase3_actor")
    effective_client = getattr(p3_mod, "llm_client", llm_client) if p3_mod else llm_client

    prose_label = "Narrator Prose" if (is_narrator or is_solo or character is None) else f"Prose: {character.name}"

    async def _token_generator() -> AsyncIterator[str]:
        try:
            cache_breakpoints = compute_four_zone_cache_breakpoints(messages)
            stream_kwargs = _build_phase4_stream_kwargs(
                effective_client, actor_prof, cache_breakpoints
            )
            with telemetry_phase_scope("phase4_prose", prose_label):
                async for delta in effective_client.stream_chat(messages, **stream_kwargs):
                    yield delta
        except (ContentFilterBlockedError, EmptyTruncatedOutputError):
            raise
        except Exception as exc:
            if not settings.allow_offline_fallback:
                raise
            logger.warning("Actor live streaming failed (%s); using offline simulated prose.", exc)
            simulated = build_offline_simulated_prose(
                user_message=user_message, character=character, previous_state=previous_state,
                active_location=active_location, neighbors=neighbors, recalled_items=recalled_items,
                pre_turn=pre_turn, present_characters=present_characters,
                all_character_states=all_character_states, is_narrator=is_narrator, is_solo=is_solo,
                narrative_mode=narrative_mode, narrator_directive=narrator_directive,
                established_cognition=primary_cognition, established_cognitions=cogs_map,
                include_cognition=is_legacy_single_pass, persona_snapshot=persona_snapshot,
                current_player_state=current_player_state, decomposed_message=decomposed_message,
                remote_comms_characters=remote_comms_characters,
                remote_comms_medium=remote_comms_medium, threshold_characters=threshold_characters,
            )
            step = 18
            for i in range(0, len(simulated), step):
                yield simulated[i : i + step]
                await asyncio.sleep(0.005)

    buffer = ""
    in_cognition = is_legacy_single_pass
    cognition_emitted = not is_legacy_single_pass
    prose_accumulator: list[str] = []

    # Leading-tag guard variables (active when not in legacy single-pass cognition)
    guard_active = not is_legacy_single_pass
    guard_buffer = ""

    async for delta in _token_generator():
        if in_cognition:
            buffer += delta
            lower_buf = buffer.lower()
            close_idx = lower_buf.find("</cognition>")
            if close_idx != -1:
                cog_end = close_idx + len("</cognition>")
                cog_raw = buffer[:cog_end]
                remainder = re.sub(r"^[\s`]*", "", buffer[cog_end:])
                primary_cognition = parse_cognition_xml(
                    cog_raw, previous_state, location_name=active_location.name
                )
                in_cognition = False
                cognition_emitted = True
                yield {
                    "event": "cognition_complete",
                    "data": primary_cognition.model_dump(),
                }
                if remainder:
                    prose_accumulator.append(remainder)
                    yield {"event": "prose_delta", "data": {"delta": remainder}}
            elif (
                len(buffer) > 120
                and "<cognition" not in lower_buf
                and "<think" not in lower_buf
                and "<recall" not in lower_buf
            ):
                in_cognition = False
                cognition_emitted = True
                primary_cognition = CognitionBlock(
                    recall="",
                    feeling=previous_state.mood_label,
                    valence=previous_state.valence,
                    arousal=previous_state.arousal,
                    want=previous_state.active_want,
                    plan=previous_state.active_plan,
                    skipped=True,
                )
                yield {
                    "event": "cognition_complete",
                    "data": primary_cognition.model_dump(),
                }
                prose_accumulator.append(buffer)
                yield {"event": "prose_delta", "data": {"delta": buffer}}
            else:
                yield {"event": "cognition_delta", "data": {"raw_buffer": buffer}}
        elif guard_active:
            guard_buffer += delta
            stripped = guard_buffer.lstrip()
            if not stripped:
                continue
            if not stripped.startswith("<"):
                guard_active = False
                prose_accumulator.append(guard_buffer)
                yield {"event": "prose_delta", "data": {"delta": guard_buffer}}
                guard_buffer = ""
            else:
                lower = stripped.lower()
                if "</cognition>" in lower:
                    idx = lower.find("</cognition>") + len("</cognition>")
                    remainder = stripped[idx:].lstrip()
                    guard_active = False
                    guard_buffer = ""
                    if remainder:
                        prose_accumulator.append(remainder)
                        yield {"event": "prose_delta", "data": {"delta": remainder}}
                elif "</think>" in lower:
                    idx = lower.find("</think>") + len("</think>")
                    remainder = stripped[idx:].lstrip()
                    guard_active = False
                    guard_buffer = ""
                    if remainder:
                        prose_accumulator.append(remainder)
                        yield {"event": "prose_delta", "data": {"delta": remainder}}
                elif "</door_decision>" in lower:
                    idx = lower.find("</door_decision>") + len("</door_decision>")
                    remainder = stripped[idx:].lstrip()
                    guard_active = False
                    guard_buffer = ""
                    if remainder:
                        prose_accumulator.append(remainder)
                        yield {"event": "prose_delta", "data": {"delta": remainder}}
                elif len(stripped) > 120 and not any(
                    t in lower for t in ("<cognition", "<think", "<recall", "<door_decision")
                ):
                    guard_active = False
                    prose_accumulator.append(guard_buffer)
                    yield {"event": "prose_delta", "data": {"delta": guard_buffer}}
                    guard_buffer = ""
        else:
            prose_accumulator.append(delta)
            yield {"event": "prose_delta", "data": {"delta": delta}}

    if in_cognition and not cognition_emitted:
        lower_buf = buffer.lower()
        if "<cognition" in lower_buf or "<recall" in lower_buf:
            primary_cognition = parse_cognition_xml(
                buffer, previous_state, location_name=active_location.name
            )
        else:
            primary_cognition = CognitionBlock(
                recall="",
                feeling=previous_state.mood_label,
                valence=previous_state.valence,
                arousal=previous_state.arousal,
                want=previous_state.active_want,
                plan=previous_state.active_plan,
                skipped=True,
            )
        yield {"event": "cognition_complete", "data": primary_cognition.model_dump()}
        cleaned = strip_xml_tag_blocks(buffer, ("cognition", "door_decision")).strip()
        if cleaned:
            prose_accumulator.append(cleaned)
            yield {"event": "prose_delta", "data": {"delta": cleaned}}
    elif guard_buffer:
        cleaned = strip_xml_tag_blocks(
            guard_buffer, ("cognition", "think", "door_decision"), strip_trailing_ws=True
        ).strip()
        if cleaned:
            prose_accumulator.append(cleaned)
            yield {"event": "prose_delta", "data": {"delta": cleaned}}

    final_prose = "".join(prose_accumulator).strip()
    yield {
        "event": "actor_finished",
        "data": {
            "cognition": primary_cognition.model_dump(),
            "cognitions": {cid: c.model_dump() for cid, c in cogs_map.items()},
            "raw_prose": final_prose,
        },
    }
