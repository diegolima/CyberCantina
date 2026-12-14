"""Heuristic delta extraction and LLM character post-turn state agent."""

from __future__ import annotations

import re

from app.config import (
    ModelProfile,
    settings,
)
from app.engine.affective_engine import (
    ensure_snapshot_care_state,
    render_zone4_affective_block,
)
from collections.abc import Sequence
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.telemetry import telemetry_phase_scope
from app.engine.mentions import (
    DecomposedUserMessage,
    filter_user_message_for_character,
)
from app.engine.parties import find_member_party, is_character_escorting_in_text
from app.prompts import PROMPT_KEY_CHARACTER_POST_TURN
from app.prompts.renderer import (
    get_default_prompt,
    render_template,
)
from app.schemas.affective import (
    AgencyLevel,
    CopingLevel,
    FeelingTone,
    IntensityLevel,
    OrdinalImpact,
    RelationalEventSpec,
    ThreatLevel,
)
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
    MemoryShard,
)
from app.schemas.party import USER_PARTY_MEMBER_ID, PartyRecord
from app.schemas.physical import (
    extract_heuristic_physical_state,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    ExtractedCharacterMemory,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationNode,
    NeighborLocationView,
)
from typing import Literal

from app.engine.char_agent.inventory import resolve_roll_for_character
from app.engine.char_agent.prompt_helpers import (
    build_character_post_turn_user_prompt,
    finalize_character_agent_delta,
)
from app.engine.char_agent.matching import (
    _GENERIC_ITEM_ADJECTIVES,
    logger,
    normalize_inventory_item,
    normalize_mood_label,
)

def _extract_scoped_heuristic_inventory(
    *,
    character: CharacterRecord,
    is_active_speaker: bool,
    present_characters: list[CharacterRecord],
    user_message: str,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
) -> tuple[list[str], list[str], list[str], list[str]]:
    """Deterministic per-character item extractor returning (equipped, unequipped, obtained, removed)."""
    other_chars = [c for c in present_characters if c.id != character.id]
    char_first = character.name.split()[0].lower() if character.name.split() else character.name.lower()

    def _mentions_other_npc_exclusively(segment: str) -> bool:
        seg_low = segment.lower()
        mentions_self = character.name.lower() in seg_low or (
            len(char_first) >= 3 and bool(re.search(rf"\b{re.escape(char_first)}\b", seg_low))
        )
        if mentions_self:
            return False
        for oc in other_chars:
            oc_first = oc.name.split()[0].lower() if oc.name.split() else oc.name.lower()
            if oc.name.lower() in seg_low or (
                len(oc_first) >= 3 and re.search(rf"\b{re.escape(oc_first)}\b", seg_low)
            ):
                return True
        return False

    def _segment_applies_to_character(segment: str, *, from_user_msg: bool) -> bool:
        seg_low = segment.lower()
        mentions_self = character.name.lower() in seg_low or (
            len(char_first) >= 3 and bool(re.search(rf"\b{re.escape(char_first)}\b", seg_low))
        )
        if mentions_self:
            return True
        if _mentions_other_npc_exclusively(segment):
            return False
        if from_user_msg:
            # In user message, "give you / hand you" applies to active speaker; "I pick up" is the player!
            if is_active_speaker and re.search(r"\b(?:hand|hands|give|gives|pass|passes|toss|tosses)\s+(?:you|her|him)\b", seg_low):
                return True
            if is_active_speaker and len(present_characters) == 1:
                # Preserve legacy single-character deterministic behavior where user/prose combined cues apply
                if not re.search(r"\bi\s+(?:pick up|pocket|grab|put on|wear|don)\b", seg_low):
                    return True
            return False
        return is_active_speaker

    items_equipped: list[str] = []
    items_unequipped: list[str] = []
    items_obtained: list[str] = []
    items_removed: list[str] = []

    current_all = [*prev_state.equipped, *prev_state.inventory]
    segments: list[tuple[str, bool]] = [
        *[(s, True) for s in re.split(r"(?<=[.!?])\s+|\n+", user_message) if s.strip()],
        *[(s, False) for s in re.split(r"(?<=[.!?])\s+|\n+", raw_prose) if s.strip()],
    ]

    for seg, from_user in segments:
        seg_low = seg.lower()

        # Check direct user handoff to a named character: "I hand Viktor the wrench" / "give Kira the keycard"
        if from_user and (
            character.name.lower() in seg_low
            or (len(char_first) >= 3 and re.search(rf"\b{re.escape(char_first)}\b", seg_low))
        ):
            named_give = re.finditer(
                rf"\b(?:hand|hands|give|gives|pass|passes|toss|tosses)\s+{re.escape(char_first)}(?:\s+[a-z]+)?\s+"
                r"(?:(?:an|a|the|my|this)\b\s*)?([a-z0-9][a-z0-9\s\-]{2,32}?)"
                r"(?=[.,;!?'\")\n]|$|\s+(?:and|before|while|to|from|in)\b)",
                seg,
                re.I,
            )
            for m in named_give:
                obj = m.group(1).strip()
                if len(obj) >= 3:
                    items_obtained.append(obj[0].upper() + obj[1:])

        if not _segment_applies_to_character(seg, from_user_msg=from_user):
            continue

        # 1. Holster / stow into carried inventory (unequip without dropping)
        if re.search(r"\b(holsters?|stows?|sheathes?|tucks?\s+away|puts?\s+away)\b", seg_low):
            for eq_item in prev_state.equipped:
                norm = normalize_inventory_item(eq_item)
                if not norm:
                    continue
                tokens = [w for w in re.findall(r"[a-z0-9]{4,}", norm) if w not in _GENERIC_ITEM_ADJECTIVES]
                if norm in seg_low or any(re.search(rf"\b{re.escape(tok)}\b", seg_low) for tok in tokens):
                    items_unequipped.append(eq_item.name if isinstance(eq_item, ItemInstance) else str(eq_item))

        # 2. Remove / drop / hand over / take off
        if re.search(
            r"\b(take off|takes off|took off|remove|removes|removed|shed|sheds|unfasten|unfastens|"
            r"strip off|strips off|drop|drops|dropped|hand over|hands over|give|gives|gave|toss|tosses|discard|discards)\b",
            seg_low,
        ):
            for item in current_all:
                if isinstance(item, ItemInstance) and "permanent" in item.flags:
                    continue
                norm = normalize_inventory_item(item)
                if not norm:
                    continue
                item_label = item.name if isinstance(item, ItemInstance) else str(item)
                if norm in seg_low:
                    items_removed.append(item_label)
                    continue
                tokens = [w for w in re.findall(r"[a-z0-9]{4,}", norm) if w not in _GENERIC_ITEM_ADJECTIVES]
                if any(re.search(rf"\b{re.escape(tok)}\b", seg_low) for tok in tokens):
                    items_removed.append(item_label)

        # 3. Wear / equip / draw
        wear_matches = re.finditer(
            r"\b(?:put on|puts on|pull on|pulls on|slip into|slips into|wear|wears|don|dons|draws?|equips?|wields?)\s+"
            r"(?:(?:an|a|the|my|her|his|their|your)\b\s*)?([a-z0-9][a-z0-9\s\-]{2,32}?)"
            r"(?=[.,;!?'\")\n]|$|\s+(?:and|before|while|to|over|under|as|from|in)\b)",
            seg,
            re.I,
        )
        for m in wear_matches:
            garment = m.group(1).strip()
            if len(garment) >= 3 and garment.lower() not in {"it", "them", "this", "that", "gun", "closer", "breath"}:
                items_equipped.append(garment[0].upper() + garment[1:])

        # 4. Obtain / pick up / pocket
        acquire_matches = re.finditer(
            r"\b(?:pick up|picks up|pocket|pockets|grab|grabs|catch|catches|snatch|snatches|"
            r"hand you|hands you|give you|gives you|hand her|hands her|hand him|hands him|give her|gives her|give him|gives him)\s+"
            r"(?:(?:an|a|the|my|her|his|their|your)\b\s*)?([a-z0-9][a-z0-9\s\-]{2,32}?)"
            r"(?=[.,;!?'\")\n]|$|\s+(?:and|before|while|to|from|off|on|in|into|across)\b)",
            seg,
            re.I,
        )
        for m in acquire_matches:
            obj = m.group(1).strip()
            if len(obj) >= 3 and obj.lower() not in {"it", "them", "this", "that", "him", "her", "me", "you"}:
                items_obtained.append(obj[0].upper() + obj[1:])

    return items_equipped, items_unequipped, items_obtained, items_removed


_HEURISTIC_CONSUME_RE = re.compile(
    r"\b(?:drink|drinks|drank|eat|eats|ate|swallow|swallows|swallowed|"
    r"burn|burns|burned|burnt|tear\s+up|tears\s+up|tore\s+up|shatter|shatters|shattered|"
    r"expend|expends|expended|consume|consumes|consumed|finish\s+off|finishes\s+off)\b",
    re.IGNORECASE,
)


def _extract_scoped_heuristic_consumed_items(
    *,
    user_message: str,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
) -> list[str]:
    """Identify held items consumed or destroyed in prose for offline heuristic deltas."""
    consumed: list[str] = []
    combined = f"{user_message}\n{raw_prose}"
    for seg in re.split(r"(?<=[.!?])\s+|\n+", combined):
        seg_clean = seg.strip()
        if not seg_clean or not _HEURISTIC_CONSUME_RE.search(seg_clean):
            continue
        seg_low = seg_clean.lower()
        for item in [*prev_state.equipped, *prev_state.inventory]:
            if isinstance(item, ItemInstance) and "permanent" in item.flags:
                continue
            norm = normalize_inventory_item(item)
            if not norm:
                continue
            label = item.name if isinstance(item, ItemInstance) else str(item)
            if norm in seg_low or any(
                re.search(rf"\b{re.escape(tok)}\b", seg_low)
                for tok in re.findall(r"[a-z0-9]{4,}", norm)
                if tok not in _GENERIC_ITEM_ADJECTIVES
            ):
                if label not in consumed:
                    consumed.append(label)
    return consumed


def _split_consumed_from_removed(
    *,
    user_message: str,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
    inv_rem: list[str],
) -> tuple[list[str], list[str]]:
    inv_consumed = _extract_scoped_heuristic_consumed_items(
        user_message=user_message, raw_prose=raw_prose, prev_state=prev_state
    )
    if not inv_consumed:
        return inv_rem, []
    consumed_norms = {normalize_inventory_item(x) for x in inv_consumed}
    return [r for r in inv_rem if normalize_inventory_item(r) not in consumed_norms], inv_consumed


def _extract_scoped_char_physical_state(
    *,
    character_name: str,
    is_speaker: bool,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
) -> tuple[str, str]:
    char_first_low = character_name.split()[0].lower() if character_name.split() else character_name.lower()
    char_prose_segments: list[str] = []
    for seg in re.split(r"(?<=[.!?])\s+|\n+", raw_prose):
        s_clean = seg.strip()
        if not s_clean:
            continue
        s_low = s_clean.lower()
        mentions_self = character_name.lower() in s_low or (
            len(char_first_low) >= 3 and bool(re.search(rf"\b{re.escape(char_first_low)}\b", s_low))
        )
        if mentions_self or is_speaker:
            char_prose_segments.append(s_clean)
    return extract_heuristic_physical_state(
        "\n".join(char_prose_segments),
        prev_stance=prev_state.physical_stance,
        prev_context=prev_state.physical_context,
    )


def heuristic_character_agent_delta(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    present_characters: list[CharacterRecord],
    extracted_memories_fn=None,
    user_message_override: str | None = None,
    active_parties: Sequence[PartyRecord] | None = None,
) -> CharacterAgentDelta:
    """Deterministic per-character state delta used when running without a live Clerk LLM."""
    is_speaker = completed_turn.actor_id == character.id
    user_msg = user_message_override if user_message_override is not None else completed_turn.user_message
    raw_prose = completed_turn.raw_prose
    pre_turn = completed_turn.pre_turn
    combined_lower = f"{user_msg}\n{raw_prose}".lower()
    user_msg_lower = user_msg.lower()

    # 1. Categorical CARE Mood, Appraisal & Legacy Float Fallback (anchored strictly to prev_state)
    affect_tone: FeelingTone | None = None
    affect_intensity: IntensityLevel | None = None
    affect_agency: AgencyLevel | None = None
    scene_threat: ThreatLevel = "none"
    scene_coping: CopingLevel = "adequate"
    goal_congruence: OrdinalImpact = "none"
    scene_surprise: IntensityLevel = "calm"

    char_cog = (
        (completed_turn.cognitions or {}).get(character.id)
        if hasattr(completed_turn, "cognitions") and completed_turn.cognitions
        else (completed_turn.cognition if is_speaker else None)
    )
    char_roll = resolve_roll_for_character(pre_turn, character.id)

    if char_cog and not char_cog.skipped:
        imp = char_cog.to_feeling_impulse()
        affect_tone = imp.tone
        affect_intensity = imp.intensity
        affect_agency = imp.agency
        scene_threat = imp.threat
        scene_coping = imp.coping
        val_delta = round(char_cog.valence - prev_state.valence, 2)
        ar_delta = round(char_cog.arousal - prev_state.arousal, 2)
        mood = normalize_mood_label(char_cog.feeling, fallback=prev_state.mood_label)
        updated_want = char_cog.want or None
    elif char_roll:
        updated_want = None
        if char_roll.outcome_tier == "Critical Failure":
            affect_tone = "anguished"
            affect_intensity = "extreme"
            affect_agency = "helpless"
            scene_threat = "high"
            scene_coping = "overwhelmed"
            goal_congruence = "strong_neg"
            scene_surprise = "extreme"
            val_delta = -0.35
            ar_delta = 0.35
            mood = "Shaken, critical setback"
        elif char_roll.outcome_tier == "Failure with Consequences":
            affect_tone = "uneasy"
            affect_intensity = "high"
            affect_agency = "pressured"
            scene_threat = "moderate"
            scene_coping = "strained"
            goal_congruence = "mild_neg"
            scene_surprise = "moderate"
            val_delta = -0.15
            ar_delta = 0.15
            mood = "Guarded, tense strain"
        elif char_roll.outcome_tier == "Simple Failure":
            affect_tone = "guarded"
            affect_intensity = "moderate"
            affect_agency = "pressured"
            scene_threat = "low"
            scene_coping = "adequate"
            goal_congruence = "mild_neg"
            scene_surprise = "low"
            val_delta = -0.05
            ar_delta = 0.05
            mood = "Wary, thwarted attempt"
        elif char_roll.outcome_tier == "Clean Success":
            affect_tone = "content"
            affect_intensity = "moderate"
            affect_agency = "assured"
            scene_threat = "none"
            scene_coping = "adequate"
            goal_congruence = "mild_pos"
            scene_surprise = "low"
            val_delta = 0.15
            ar_delta = -0.05
            mood = "Confident, steady relief"
        else:  # Critical Success
            affect_tone = "elated"
            affect_intensity = "high"
            affect_agency = "commanding"
            scene_threat = "none"
            scene_coping = "mastery"
            goal_congruence = "strong_pos"
            scene_surprise = "high"
            val_delta = 0.30
            ar_delta = 0.15
            mood = "Triumphant, sharp breakthrough"
    else:
        updated_want = None
        sentiment_low = pre_turn.user_sentiment.lower()
        if (
            re.search(r"\b(betray(?:ed|al)?|sold .+ out|aims? a|points? a gun|threaten|traitor)\b", combined_lower)
            or "confrontational" in sentiment_low
            or "tense" in sentiment_low
        ):
            affect_tone = "hostile" if "betray" in combined_lower else "guarded"
            affect_intensity = "high"
            affect_agency = "steady"
            scene_threat = "high" if ("gun" in combined_lower or "betray" in combined_lower) else "moderate"
            scene_coping = "strained"
            goal_congruence = "strong_neg" if "betray" in combined_lower else "mild_neg"
            scene_surprise = "high" if "betray" in combined_lower else "low"
            val_delta = -0.12
            ar_delta = 0.15
            mood = "Guarded, tense vigilance"
        elif (
            "vulnerable" in sentiment_low
            or "trust" in combined_lower
            or "saved" in combined_lower
            or "restitution" in combined_lower
        ):
            affect_tone = "warm"
            affect_intensity = "moderate"
            affect_agency = "assured"
            scene_threat = "none"
            scene_coping = "adequate"
            goal_congruence = "mild_pos"
            val_delta = 0.10
            ar_delta = 0.06
            mood = "Attentive, quiet concern"
        else:
            val_delta = 0.02
            ar_delta = 0.0
            mood = normalize_mood_label(prev_state.mood_label, fallback="Observant and measured")

    # 2. Directed Relational Events & Stances (toward 'user' and co-present NPCs)
    stances: dict[str, str] = {}
    rel_events: list[RelationalEventSpec] = []
    char_first = character.name.split()[0].lower() if character.name.split() else character.name.lower()
    char_engaged = (
        is_speaker
        or character.name.lower() in combined_lower
        or (len(char_first) >= 3 and bool(re.search(rf"\b{re.escape(char_first)}\b", combined_lower)))
    )

    if char_engaged:
        if re.search(
            r"\b(betray(?:ed|al)?|sold .+ out|lied to|broke .+ trust|stabbed .+ back)\b",
            combined_lower,
        ):
            note = "Views them with sharp distrust after the exposed betrayal."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="strong_neg",
                    trust_shift="strong_neg",
                    grievance_shift="grave_wrong",
                    note=note,
                )
            )
        elif re.search(
            r"\b(make restitution|return(?:s|ed)? the stolen|atone|risked my life|saved (?:my|your|her|his) life|"
            r"shielded (?:me|you|her|him)|blood oath|solemn(?:ly)? (?:swear|vow))\b",
            combined_lower,
        ):
            note = "Holds cautious, deepening trust after restitution and shielding from harm."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="strong_pos",
                    respect_shift="strong_pos",
                    trust_shift="strong_pos",
                    grievance_shift="reconciled",
                    obligation_shift="strong_pos",
                    note=note,
                )
            )
        elif re.search(
            r"\b(aims? a|points? a gun|draws? a blade on|threaten(?:s|ed)?|kill you)\b",
            user_msg_lower,
        ):
            note = "Bracing against overt hostility and physical intimidation."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="strong_neg",
                    trust_shift="strong_neg",
                    power_shift="mild_neg",
                    grievance_shift="slighted",
                    note=note,
                )
            )
        elif re.search(
            r"\b(pathetic|coward|idiot|useless|worthless|mock(?:s|ed)?|insult(?:s|ed)?)\b",
            user_msg_lower,
        ):
            note = "Resents the open disrespect and sharp mockery."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="mild_neg",
                    respect_shift="mild_neg",
                    grievance_shift="slighted",
                    note=note,
                )
            )
        elif re.search(
            r"\b(nice jacket|you look nice|charming|flatter|sweet talk|pretty eyes|compliment|great hair)\b",
            user_msg_lower,
        ):
            note = "Registers the casual flattery without dropping deeper guard."
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="mild_pos",
                    trust_shift="none",
                    note=note,
                )
            )
        elif re.search(
            r"\b(buy you a drink|cover your tab|patch you up|here, take this|do you a favor|trust you)\b",
            user_msg_lower,
        ):
            note = "Appreciates the practical goodwill extended to them."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="mild_pos",
                    trust_shift="mild_pos",
                    obligation_shift="mild_pos",
                    note=note,
                )
            )
        elif "confrontational" in pre_turn.user_sentiment.lower():
            note = "Wary of their confrontational posture and watching their hands."
            stances["user"] = note
            rel_events.append(
                RelationalEventSpec(
                    target="user",
                    warmth_shift="mild_neg",
                    trust_shift="mild_neg",
                    note=note,
                )
            )

        for oc in present_characters:
            if oc.id == character.id:
                continue
            oc_first = oc.name.split()[0].lower() if oc.name.split() else oc.name.lower()
            oc_mentioned = oc.name.lower() in combined_lower or (
                len(oc_first) >= 3 and bool(re.search(rf"\b{re.escape(oc_first)}\b", combined_lower))
            )
            if oc_mentioned or (oc.id == completed_turn.actor_id):
                if oc.id not in prev_state.relationship_notes:
                    stances[oc.id] = f"Reading {oc.name}'s reactions closely in {active_location.name}."

    # 3. Scoped Inventory Transitions
    eq_add, eq_unequip, inv_obtain, inv_rem = _extract_scoped_heuristic_inventory(
        character=character,
        is_active_speaker=is_speaker,
        present_characters=present_characters,
        user_message=user_msg,
        raw_prose=raw_prose,
        prev_state=prev_state,
    )
    inv_rem, inv_consumed = _split_consumed_from_removed(
        user_message=user_msg, raw_prose=raw_prose, prev_state=prev_state, inv_rem=inv_rem
    )

    # 4. Independent Character Location Transition (respecting party allegiance & Phase 3 travel_intent)
    loc_transition: Literal["stay_here", "follow_player", "move_to_neighbor"] = "stay_here"
    target_loc_id: str | None = None
    char_party = find_member_party(active_parties or [], character.id)
    in_player_party = bool(
        char_party is not None
        and USER_PARTY_MEMBER_ID in char_party.member_ids
        and char_party.location_id == active_location.id
    )

    if pre_turn.spatial_intent == "stay":
        if neighbors and len(char_first) >= 3:
            depart_re = re.compile(
                rf"\b{re.escape(char_first)}\b[^.!?\n]{{0,50}}\b(?:storms?\s+out|leaves?|walks?\s+(?:into|out|toward)|heads?\s+(?:into|to|toward)|retreats?\s+(?:into|to))\b",
                re.I,
            )
            if depart_re.search(raw_prose):
                for nb in neighbors:
                    dest_words = [w.lower() for w in nb.destination.name.split() if len(w) > 3]
                    if nb.destination.name.lower() in raw_prose.lower() or any(w in raw_prose.lower() for w in dest_words):
                        loc_transition, target_loc_id = "move_to_neighbor", nb.destination.id
                        break
        if loc_transition == "stay_here" and not in_player_party and is_character_escorting_in_text(character.name, user_msg, raw_prose):
            loc_transition = "follow_player"
    elif pre_turn.spatial_intent in ("move_known", "connect_existing", "explore_new"):
        cog_intent = getattr(char_cog, "travel_intent", "default") if char_cog and not char_cog.skipped else "default"
        if in_player_party:
            loc_transition = "stay_here" if cog_intent == "stay_behind" else "follow_player"
        elif cog_intent == "follow_player" or (cog_intent != "stay_behind" and is_character_escorting_in_text(character.name, user_msg, raw_prose)):
            loc_transition = "follow_player"

    # 5. Character-Specific Personal Memories
    memories: list[ExtractedCharacterMemory] = []
    if extracted_memories_fn is not None:
        all_candidates: list[ExtractedCharacterMemory] = extracted_memories_fn(
            user_message=user_msg,
            raw_prose=raw_prose,
            present_characters=present_characters,
            active_character=next((c for c in present_characters if c.id == completed_turn.actor_id), character),
            mentioned_entities=pre_turn.mentioned_entities,
        )
        memories = [m for m in all_candidates if m.character_id == character.id]

    # 6. Physical Stance & Context Heuristic (scoped to segments involving this character)
    heur_stance, heur_ctx = _extract_scoped_char_physical_state(
        character_name=character.name,
        is_speaker=is_speaker,
        raw_prose=raw_prose,
        prev_state=prev_state,
    )

    return CharacterAgentDelta(
        mood_label=mood,
        affect_tone=affect_tone,
        affect_intensity=affect_intensity,
        affect_agency=affect_agency,
        scene_threat=scene_threat,
        scene_coping=scene_coping,
        goal_congruence=goal_congruence,
        scene_surprise=scene_surprise,
        relational_events=rel_events,
        valence_delta=val_delta,
        arousal_delta=ar_delta,
        updated_want=updated_want,
        objective_action="keep",
        objective_summary=None,
        objective_deadline_cue=None,
        stance_updates=stances,
        items_equipped=eq_add,
        items_unequipped=eq_unequip,
        items_obtained=inv_obtain,
        items_removed=inv_rem,
        items_consumed=inv_consumed,
        location_transition=loc_transition,
        target_location_id=target_loc_id,
        new_memories=memories,
        physical_stance=heur_stance,
        physical_context=heur_ctx,
    )


async def run_character_post_turn_agent(
    *,
    character: CharacterRecord,
    prev_state: CharacterStateSnapshot,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    present_characters: list[CharacterRecord],
    all_participants: list[CharacterRecord],
    active_shards: list[MemoryShard],
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
    extracted_memories_fn=None,
    persona_name: str | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    campaign_elapsed_minutes: int = 0,
    active_parties: Sequence[PartyRecord] | None = None,
    world_time_label: str | None = None,
    disruption_note: str | None = None,
) -> CharacterAgentDelta:
    """Execute a focused Post-Turn Character State Agent for a single present character."""
    clerk_prof = profile or settings.clerk_profile
    name_map = {c.id: c.name for c in all_participants}
    name_map[character.id] = character.name

    prior_care = ensure_snapshot_care_state(
        prev_state,
        character.baseline_psyche,
        elapsed_minutes=campaign_elapsed_minutes,
    )
    co_present_ids = {c.id for c in present_characters if c.id != character.id}
    affective_block = render_zone4_affective_block(
        prior_care,
        character_name=character.name,
        persona_name=persona_name,
        character_name_map=name_map,
        active_speaker_id=completed_turn.actor_id,
        co_present_ids=co_present_ids,
    )
    eff_parties = (
        list(active_parties)
        if active_parties is not None
        else list(completed_turn.world_snapshot.parties or [])
    )
    visible_user_msg = filter_user_message_for_character(
        completed_turn.user_message,
        target_character_id=character.id,
        campaign_characters=all_participants,
        remote_character_ids=set(completed_turn.pre_turn.remote_comms_character_ids or ()) or None,
    )
    system_prompt = render_template(
        prompt_template or get_default_prompt(PROMPT_KEY_CHARACTER_POST_TURN),
        character_name=character.name,
        character_id=character.id,
    )
    user_prompt = build_character_post_turn_user_prompt(
        character=character,
        prev_state=prev_state,
        completed_turn=completed_turn,
        active_location=active_location,
        neighbors=neighbors,
        present_characters=present_characters,
        active_shards=active_shards,
        name_map=name_map,
        affective_block=affective_block,
        eff_parties=eff_parties,
        visible_user_msg=visible_user_msg,
        world_time_label=world_time_label,
        disruption_note=disruption_note,
    )

    try:
        with telemetry_phase_scope("phase5_clerk", f"Character Agent: {character.name}"):
            delta = await llm_client.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                CharacterAgentDelta,
                profile=clerk_prof,
                temperature=0.25,
            )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        if not settings.allow_offline_fallback:
            raise
        logger.warning(
            "Character State Agent for '%s' failed (%s); falling back to heuristic character delta.",
            character.name,
            exc,
        )
        delta = heuristic_character_agent_delta(
            character=character,
            prev_state=prev_state,
            completed_turn=completed_turn,
            active_location=active_location,
            neighbors=neighbors,
            present_characters=present_characters,
            extracted_memories_fn=extracted_memories_fn,
            user_message_override=visible_user_msg,
            active_parties=eff_parties,
        )

    return finalize_character_agent_delta(
        delta,
        character=character,
        prev_state=prev_state,
        persona_name=persona_name,
        all_participants=all_participants,
    )
