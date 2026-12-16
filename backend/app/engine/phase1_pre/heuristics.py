"""Offline deterministic heuristic analyzer and entity keyword prioritization for Phase 1."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import random
import re

from app.engine.mentions import DecomposedUserMessage, MentionTargetScope
from app.engine.movement import has_spelled_clock_time
from app.engine.parties import build_party_invite_roll_directives
from app.engine.phase1_pre.disclosures_and_dice import (
    detect_persona_disclosures_token_matching,
    resolve_character_dice_checks,
    select_speaker_order,
)
from app.engine.phase1_pre.threshold import detect_threshold_target_heuristic
from app.engine.spatial_geometry import CandidateKnownLocation, normalize_location_name_key
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, ItemInstance
from app.schemas.party import PartyActionSpec
from app.schemas.persona import PersonaItemInstance, PersonaRecord
from app.schemas.turn import (
    CharacterCheckSpec,
    DiceMode,
    DiceRollResult,
    MechanicsTrigger,
    PreTurnAnalysis,
    PreTurnLLMOutput,
)
from app.schemas.world import LocationNode, NeighborLocationView

_RISKY_ACTION_PATTERNS: list[tuple[re.Pattern[str], str, int]] = [
    (
        re.compile(r"\b(hack|decrypt|slice|bypass|crack|override|jack in)\b", re.I),
        "Tech / Intrusion",
        14,
    ),
    (
        re.compile(r"\b(picklock|pick the lock|jimmy|force open|pry open|kick open|breach)\b", re.I),
        "Infiltration / Force",
        13,
    ),
    (
        re.compile(r"\b(sneak|slip past|hide|conceal|palm|pickpocket|steal)\b", re.I),
        "Stealth / Sleight of Hand",
        13,
    ),
    (
        re.compile(
            r"\b(bluff|lie|deceive|intimidate|threaten|convince|persuade|bribe)\b",
            re.I,
        ),
        "Social / Leverage",
        12,
    ),
    (
        re.compile(r"\b(shoot|fire|stab|strike|disarm|grapple|dodge|draw my gun)\b", re.I),
        "Combat Reflexes",
        14,
    ),
]

_HOSTILE_WORDS = {"gun", "weapon", "shut up", "lie", "lying", "betray", "kill", "syndicate", "threat"}
_VULNERABLE_WORDS = {"bleeding", "hurt", "help", "scared", "dying", "wound", "sorry", "please", "trust"}
_SARCASTIC_WORDS = {"sure", "right", "whatever", "charming", "relax", "calm down"}

PHASE1_KNOWN_ENTITIES_LIMIT = 60

_ENTITY_MATCH_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "from", "with", "into", "over", "under", "this", "that",
        "these", "those", "about", "after", "before", "room", "area", "zone", "old",
        "new", "dark", "light", "small", "large", "item", "note", "key",
    }
)
_ENTITY_TOKEN_RE = re.compile(r"[a-z0-9]+")

_GENERIC_DIR_STOPWORDS = {
    "back", "from", "into", "onto", "toward", "towards", "door", "doorway",
    "passage", "route", "path", "return", "came", "west", "east", "north", "south",
}
_MOVE_VERBS = (
    "go to", "head to", "walk to", "walk into", "walk back", "go back",
    "head back", "return to", "step into", "enter", "head out", "go through",
    "up the", "down to", "follow me to", "walk ", "head ", "sprint ", "run ",
    "climb ", "descend ", "ascend ", "crawl ", "backroom", "clinic", "alley",
    "mezzanine", "tunnels", "hatch",
)

_SCHEDULE_QUERY_PHRASES: tuple[str, ...] = (
    "routine",
    "schedule",
    "timetable",
    "itinerary",
    "appointment",
    "what are your plans",
    "got plans",
    "have plans",
    "any plans",
    "your plans",
    "plans later",
    "plans tonight",
    "plans tomorrow",
    "plans for today",
    "plans for the day",
    "plans for tonight",
    "plans for tomorrow",
    "free later",
    "free tonight",
    "free tomorrow",
    "are you free",
    "busy later",
    "busy tonight",
    "busy tomorrow",
    "where will you be",
    "where can i find you",
    "where are you going",
    "where are you headed",
    "when do you leave",
    "when are you leaving",
    "what time do you",
    "off work",
    "on shift",
    "your shift",
    "work shift",
    "meet at",
    "meet up at",
    "every day",
    "usually do",
    "normally do",
)
_SCHEDULE_WEEKDAY_PHRASE_RE = re.compile(
    r"\b(?:on|every)\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b",
    re.I,
)
_SCHEDULE_CLOCK_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\b")


def detect_schedule_query_heuristic(user_message: str) -> bool:
    """Linear O(n) fallback detector for schedule, plan, availability, or appointment queries."""
    cleaned = (user_message or "").strip().lower()
    if not cleaned:
        return False
    if any(phrase in cleaned for phrase in _SCHEDULE_QUERY_PHRASES):
        return True
    if _SCHEDULE_CLOCK_TIME_RE.search(cleaned):
        return True
    if has_spelled_clock_time(cleaned):
        return True
    if _SCHEDULE_WEEKDAY_PHRASE_RE.search(cleaned):
        return True
    return False


def _infer_heuristic_sentiment(
    msg_lower: str,
    decomposed_message: DecomposedUserMessage | None,
    remote_characters: Sequence[CharacterRecord] | None = None,
) -> tuple[str, str]:
    if any(w in msg_lower for w in _VULNERABLE_WORDS):
        sentiment = "urgent, strained, showing vulnerability"
        subtext = "Seeking immediate aid or testing whether they are safe here."
    elif any(w in msg_lower for w in _HOSTILE_WORDS):
        sentiment = "tense, confrontational, guarded"
        subtext = "Applying pressure or bracing for a confrontation."
    elif any(w in msg_lower for w in _SARCASTIC_WORDS):
        sentiment = "dry, deflecting, guardedly casual"
        subtext = "Using humor or deflection to mask underlying tension."
    else:
        sentiment = "focused, observant, direct"
        subtext = "Engaging directly with the situation and gauging reaction."

    if decomposed_message and decomposed_message.remote_whispers:
        rem_allowed = {c.id for c in remote_characters} if remote_characters is not None else None
        rem_names = ", ".join(
            w.character_name
            for w in decomposed_message.remote_whispers
            if rem_allowed is None or w.character_id in rem_allowed
        )
        if rem_names:
            subtext += f" Comms transmission directed off-site to {rem_names}."
    return sentiment, subtext


def _infer_heuristic_spatial_intent(
    user_message: str,
    msg_lower: str,
    neighbors: list[NeighborLocationView],
    party_action: PartyActionSpec | None,
    other_known_locations: list[CandidateKnownLocation] | None,
) -> tuple[str, str | None]:
    if party_action is not None or not any(v in msg_lower for v in _MOVE_VERBS):
        return "stay", None

    for nb in neighbors:
        dest_words = [w.lower() for w in nb.destination.name.split() if len(w) > 3]
        if nb.destination.name.lower() in msg_lower or any(
            re.search(rf"\b{re.escape(w)}\b", msg_lower) for w in dest_words
        ):
            return "move_known", nb.destination.name

    if other_known_locations:
        is_retrace = any(
            kw in msg_lower for kw in ("back through", "retrace", "return along", "via the")
        )
        for cand in other_known_locations:
            norm_cand = normalize_location_name_key(cand.location.name)
            if cand.location.name.lower() in msg_lower or (
                len(norm_cand) >= 3 and re.search(rf"\b{re.escape(norm_cand)}\b", msg_lower)
            ):
                intent = "move_known" if (is_retrace and cand.shortest_path is not None) else "connect_existing"
                return intent, cand.location.name

    for nb in neighbors:
        dir_words = [
            w.lower()
            for w in nb.direction_label.split()
            if len(w) > 3 and w.lower() not in _GENERIC_DIR_STOPWORDS
        ]
        if any(w in msg_lower for w in dir_words):
            return "move_known", nb.destination.name

    if re.search(
        r"\b(kick open|step into the|head into the|open the door to|explore the|"
        r"(?:walk|head|run|sprint|step|climb|descend|ascend|crawl)[^.\n]{0,40}\binto\s+(?:the|an?))\b",
        msg_lower,
    ):
        return "explore_new", user_message[:80]

    return "stay", None


_REMOTE_SOCIAL_INFLUENCE_RE = re.compile(
    r"\b(bluff|lie|lying|deceive|intimidate|threaten|convince|persuade|bribe|promise|trust|swear|beg|warn|deal)\b",
    re.I,
)


def _build_heuristic_character_checks(
    msg_lower: str,
    room_chars: list[CharacterRecord],
    party_action: PartyActionSpec | None,
    decomposed_message: DecomposedUserMessage | None,
    remote_characters: Sequence[CharacterRecord] = (),
) -> list[CharacterCheckSpec]:
    char_checks: list[CharacterCheckSpec] = []
    if party_action and party_action.kind == "invite":
        room_by_id = {c.id: c for c in room_chars}
        persuasive_pitch = bool(
            re.search(
                r"\b(please|convince|persuade|trust|promise|pay|share|need you|with me|cover my|watch my|backup)\b",
                msg_lower,
            )
        )
        if persuasive_pitch:
            target_ids = party_action.target_character_ids or [c.id for c in room_chars]
            for tid in target_ids:
                if tid in room_by_id:
                    t_name = room_by_id[tid].name
                    char_checks.append(
                        CharacterCheckSpec(
                            character_id=tid,
                            requires_roll=True,
                            check_role="active_attempt",
                            action_description=f"Player persuading {t_name} to join the party",
                            skill_or_approach="Social / Persuasion",
                            difficulty_class=12,
                            relevant_modifier=1,
                        )
                    )
    if decomposed_message:
        for w in decomposed_message.whispers:
            if w.target_scope == MentionTargetScope.LOCAL and w.sensory_parts:
                sensory_text = " ".join(w.sensory_parts).lower()
                if any(
                    k in sensory_text
                    for k in ("shadow", "click", "noise", "sound", "threat", "wire", "hear", "see", "spot")
                ):
                    char_checks.append(
                        CharacterCheckSpec(
                            character_id=w.character_id,
                            requires_roll=True,
                            check_role="active_attempt",
                            action_description=f"Perceiving sensory cue: {w.sensory_parts[0][:50]}",
                            skill_or_approach="Perception",
                            difficulty_class=12,
                            relevant_modifier=1,
                        )
                    )
        remote_by_id = {c.id: c for c in remote_characters}
        seen_remote_ids: set[str] = set()
        for w in decomposed_message.whispers:
            if (
                w.target_scope == MentionTargetScope.REMOTE
                and w.character_id in remote_by_id
                and w.character_id not in seen_remote_ids
            ):
                remote_line = " ".join([*w.speech_parts, *w.sensory_parts])
                if _REMOTE_SOCIAL_INFLUENCE_RE.search(remote_line):
                    seen_remote_ids.add(w.character_id)
                    r_name = remote_by_id[w.character_id].name
                    char_checks.append(
                        CharacterCheckSpec(
                            character_id=w.character_id,
                            requires_roll=True,
                            check_role="contested_reaction",
                            action_description=f"Player attempting social influence over comms with {r_name}",
                            skill_or_approach="Social / Persuasion",
                            difficulty_class=12,
                            relevant_modifier=1,
                        )
                    )
    return char_checks


def _build_heuristic_llm_output(
    user_message: str,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    known_entities: list[str],
    present_characters: list[CharacterRecord] | None = None,
    previous_speaker_id: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None = None,
    already_unlocked_keys: set[str] | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    party_action: PartyActionSpec | None = None,
    other_known_locations: list[CandidateKnownLocation] | None = None,
    remote_characters: Sequence[CharacterRecord] = (),
    edge_block_overrides: Mapping[str, bool] | None = None,
    waiting_visitors: Sequence[tuple[str, str, list[str]]] = (),
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> PreTurnLLMOutput:
    """Deterministic extractor producing structured PreTurnLLMOutput without invoking RNG."""
    _ = active_location
    msg_lower = user_message.lower()
    sentiment, subtext = _infer_heuristic_sentiment(msg_lower, decomposed_message, remote_characters)

    mentioned: list[str] = []
    for ent in known_entities:
        if ent.lower() in msg_lower and ent not in mentioned:
            mentioned.append(ent)

    spatial_intent, target_hint = _infer_heuristic_spatial_intent(
        user_message, msg_lower, neighbors, party_action, other_known_locations
    )

    mechanics = MechanicsTrigger(requires_roll=False)
    for pattern, skill, dc in _RISKY_ACTION_PATTERNS:
        match = pattern.search(user_message)
        if match:
            mechanics = MechanicsTrigger(
                requires_roll=True,
                action_description=f"Attempting '{match.group(0)}' ({user_message[:70].strip()})",
                skill_or_approach=skill,
                difficulty_class=dc,
                relevant_modifier=1,
            )
            break

    queries = [user_message.strip()]
    if mentioned:
        queries.append(" ".join(mentioned))

    room_chars = present_characters or []
    has_library_room_chars = any(c.character_scope != "world_bundled" for c in room_chars)
    pub_lower = (
        decomposed_message.public_text.lower()
        if decomposed_message is not None
        else msg_lower
    )
    heuristic_speaker_pool = (
        [
            c
            for c in room_chars
            if c.character_scope != "world_bundled"
            or (decomposed_message and c.id in decomposed_message.whispers_by_character_id)
            or (party_action and c.id in (party_action.target_character_ids or ()))
            or (c.name and c.name.lower() in pub_lower)
        ]
        if has_library_room_chars
        else room_chars
    ) or room_chars
    speaker_order = select_speaker_order(
        user_message,
        heuristic_speaker_pool,
        previous_speaker_id=previous_speaker_id,
        decomposed_message=decomposed_message,
    )
    if party_action and party_action.target_character_ids:
        room_id_set = {c.id for c in room_chars}
        prioritized = [cid for cid in party_action.target_character_ids if cid in room_id_set]
        if prioritized:
            speaker_order = prioritized + [cid for cid in speaker_order if cid not in prioritized]
    active_speaker_id = speaker_order[0] if speaker_order else None

    char_checks = _build_heuristic_character_checks(
        msg_lower, room_chars, party_action, decomposed_message, remote_characters
    )

    revealed_keys: list[str] = []
    if (persona_snapshot is not None or subject_character is not None) and len(room_chars) > 0:
        revealed_keys = detect_persona_disclosures_token_matching(
            user_message=user_message,
            persona_snapshot=persona_snapshot,
            current_player_items=current_player_items,
            already_unlocked_keys=already_unlocked_keys,
            subject_character=subject_character,
            subject_state=subject_state,
        )

    threshold_target_loc_id = detect_threshold_target_heuristic(
        user_message,
        neighbors,
        active_location_id=active_location.id,
        edge_block_overrides=edge_block_overrides,
        waiting_visitors=waiting_visitors,
    )

    return PreTurnLLMOutput(
        user_sentiment=sentiment,
        subtext_interpretation=subtext,
        mentioned_entities=mentioned,
        memory_search_queries=queries[:2],
        spatial_intent=spatial_intent,  # type: ignore[arg-type]
        target_location_hint=target_hint,
        threshold_target_location_id=threshold_target_loc_id,
        active_speaker_id=active_speaker_id,
        speaker_order=speaker_order,
        mechanics_check=mechanics,
        character_checks=char_checks,
        revealed_persona_keys=revealed_keys,
        touches_schedule=detect_schedule_query_heuristic(user_message),
    )


def _build_persona_manifest_hint(
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None,
    *,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> str:
    manifest_lines: list[str] = []
    if subject_character is not None:
        age_val = subject_character.age or (persona_snapshot.age if persona_snapshot else None)
        age_secret = bool(subject_character.age_is_secret)
        items_cand: Sequence[PersonaItemInstance | ItemInstance] = (
            current_player_items
            if current_player_items is not None
            else (
                [*subject_state.equipped, *subject_state.inventory]
                if subject_state is not None
                else [*subject_character.equipped, *subject_character.inventory]
            )
        )
        lore_pool = subject_character.lore_entries
    elif persona_snapshot is not None:
        age_val = persona_snapshot.age
        age_secret = bool(persona_snapshot.age_is_secret)
        items_cand = (
            current_player_items
            if current_player_items is not None
            else [*persona_snapshot.equipped, *persona_snapshot.inventory]
        )
        lore_pool = persona_snapshot.lore_entries
    else:
        return ""
    if age_val and age_secret:
        manifest_lines.append(f"- key='age': Player Age ({age_val})")
    for it in items_cand:
        if it.is_secret:
            kw_str = f" [Keywords: {', '.join(it.trigger_keywords)}]" if it.trigger_keywords else ""
            manifest_lines.append(f"- key='{it.id}': Item '{it.name}'{kw_str}")
    for l in lore_pool:
        if l.is_secret:
            kw_str = f" [Keywords: {', '.join(l.trigger_keywords)}]" if l.trigger_keywords else ""
            manifest_lines.append(f"- key='{l.id}': Lore '{l.title}'{kw_str}")
    if not manifest_lines:
        return ""
    return (
        "\nSecret Persona Manifest (Candidate keys to include in revealed_persona_keys ONLY if explicitly revealed by the user's message):\n"
        + "\n".join(manifest_lines)
        + "\nIf user message explicitly reveals any secret above, include its exact key in revealed_persona_keys."
    )


def _normalize_party_invite_rolls(
    character_rolls: dict[str, DiceRollResult],
    *,
    party_action: PartyActionSpec | None,
    persona_snapshot: PersonaRecord | None = None,
    player_name: str | None = None,
) -> None:
    """Force unambiguous player-sided weighted-persuasion polarity on party-invite rolls."""
    if party_action is None or party_action.kind != "invite" or not character_rolls:
        return
    target_ids = (
        set(party_action.target_character_ids)
        if party_action.target_character_ids
        else set(character_rolls.keys())
    )
    player_label = (
        player_name.strip()
        if player_name and player_name.strip()
        else (
            persona_snapshot.name.strip()
            if persona_snapshot and persona_snapshot.name and persona_snapshot.name.strip()
            else "Player"
        )
    )
    for cid, roll in character_rolls.items():
        if cid not in target_ids or getattr(roll, "is_choice_gate", False):
            continue
        char_label = roll.character_name or cid
        roll.check_role = "active_attempt"
        roll.skill_or_approach = "Social / Persuasion"
        roll.action_description = f"{player_label} persuading {char_label} to join the party"
        plan_dir, narr_dir = build_party_invite_roll_directives(
            roll.outcome_tier,
            character_name=char_label,
            player_name=player_label,
        )
        roll.plan_directive = plan_dir
        roll.narrative_directive = narr_dir


def heuristic_pre_turn_analysis(
    user_message: str,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    known_entities: list[str],
    present_characters: list[CharacterRecord] | None = None,
    previous_speaker_id: str | None = None,
    dice_mode: DiceMode = "auto",
    manual_dice_override: int | None = None,
    rng: random.Random | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_items: list[PersonaItemInstance] | None = None,
    already_unlocked_keys: set[str] | None = None,
    party_action: PartyActionSpec | None = None,
    remote_characters: Sequence[CharacterRecord] = (),
) -> PreTurnAnalysis:
    """Fast deterministic analyzer used as fallback when no auxiliary LLM server is reachable."""
    room_chars = present_characters or []
    raw_llm = _build_heuristic_llm_output(
        user_message=user_message,
        active_location=active_location,
        neighbors=neighbors,
        known_entities=known_entities,
        present_characters=room_chars,
        previous_speaker_id=previous_speaker_id,
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        already_unlocked_keys=already_unlocked_keys,
        party_action=party_action,
        remote_characters=remote_characters,
    )

    character_rolls = resolve_character_dice_checks(
        room_chars,
        character_checks=raw_llm.character_checks,
        fallback_trigger=raw_llm.mechanics_check,
        user_message=user_message,
        dice_mode=dice_mode,
        manual_override=manual_dice_override,
        active_speaker_id=raw_llm.active_speaker_id,
        rng=rng,
        remote_characters=remote_characters,
    )
    _normalize_party_invite_rolls(
        character_rolls,
        party_action=party_action,
        persona_snapshot=persona_snapshot,
    )

    return PreTurnAnalysis(
        **raw_llm.model_dump(),
        dice_mode=dice_mode,
        manual_dice_value=manual_dice_override if dice_mode == "forced" else None,
        character_rolls=character_rolls,
        party_action=party_action,
    )


def _entity_matches_signal(entity: str, signal_lower: str, signal_tokens: set[str]) -> bool:
    clean = entity.strip().lower()
    if len(clean) < 2 or not signal_lower:
        return False
    if re.search(rf"(?<![a-z0-9]){re.escape(clean)}(?![a-z0-9])", signal_lower):
        return True
    for tok in _ENTITY_TOKEN_RE.findall(clean):
        if len(tok) >= 3 and tok not in _ENTITY_MATCH_STOPWORDS and tok in signal_tokens:
            return True
    return False


def select_prioritized_known_entities(
    *,
    user_message: str,
    recent_turn_texts: Sequence[str] = (),
    active_scene_entities: Sequence[str] = (),
    world_pool_entities: Sequence[str] = (),
) -> list[str]:
    """Deduplicate and prioritize Phase 1 entity keywords in 4 tiers (query -> recency -> active scene -> world pool)."""
    seen_lower: set[str] = set()
    active_dedup: list[str] = []
    world_dedup: list[str] = []

    for ent in active_scene_entities:
        clean = ent.strip()
        if clean and clean.lower() not in seen_lower:
            seen_lower.add(clean.lower())
            active_dedup.append(clean)

    for ent in world_pool_entities:
        clean = ent.strip()
        if clean and clean.lower() not in seen_lower:
            seen_lower.add(clean.lower())
            world_dedup.append(clean)

    all_candidates = [*active_dedup, *world_dedup]
    if not all_candidates:
        return []

    msg_lower = (user_message or "").strip().lower()
    msg_tokens = set(_ENTITY_TOKEN_RE.findall(msg_lower)) if msg_lower else set()
    recent_lower = "\n".join(t for t in recent_turn_texts if t).strip().lower()
    recent_tokens = set(_ENTITY_TOKEN_RE.findall(recent_lower)) if recent_lower else set()

    tier1_query: list[str] = []
    tier2_recent: list[str] = []
    picked_lower: set[str] = set()

    if msg_lower:
        for ent in all_candidates:
            if _entity_matches_signal(ent, msg_lower, msg_tokens):
                tier1_query.append(ent)
                picked_lower.add(ent.lower())

    if recent_lower:
        for ent in all_candidates:
            low = ent.lower()
            if low in picked_lower:
                continue
            if _entity_matches_signal(ent, recent_lower, recent_tokens):
                tier2_recent.append(ent)
                picked_lower.add(low)

    tier3_scene = [ent for ent in active_dedup if ent.lower() not in picked_lower]
    picked_lower.update(ent.lower() for ent in tier3_scene)
    tier4_world = [ent for ent in world_dedup if ent.lower() not in picked_lower]

    return [*tier1_query, *tier2_recent, *tier3_scene, *tier4_world]


def _build_phase1_mode_and_remote_hints(
    *,
    is_solo: bool,
    dice_mode: DiceMode,
    remote_characters: Sequence[CharacterRecord],
    remote_overflow_names: Sequence[str],
    decomp: DecomposedUserMessage | None,
) -> tuple[str, str, str]:
    mode_prompt_hint = ""
    if is_solo and remote_characters:
        if dice_mode == "forced":
            mode_prompt_hint = (
                "\nNote: Protagonist is physically alone in this room and dice mechanics are forced. "
                "Assign a room/protagonist check in mechanics_check if relevant, AND you may assign verbal/social "
                "checks (Persuasion, Deception, Intimidation, Negotiation) in character_checks for listed Remote Comms Targets only."
            )
        elif dice_mode == "auto":
            mode_prompt_hint = (
                "\nNote: Protagonist is physically alone in this location. Evaluate risky physical/investigative/stealth "
                "actions in mechanics_check; for listed Remote Comms Targets, ONLY assign verbal/social checks "
                "(Persuasion, Deception, Intimidation, Negotiation) in character_checks when warranted."
            )
        elif dice_mode == "disabled":
            mode_prompt_hint = "\nNote: Dice mechanics are disabled for this turn. Set character_checks=[] and mechanics_check.requires_roll=false."
    elif is_solo:
        if dice_mode == "forced":
            mode_prompt_hint = (
                "\nNote: Protagonist is alone and dice mechanics are forced for this turn. "
                "Assign a protagonist check in mechanics_check and set character_checks=[]."
            )
        elif dice_mode == "auto":
            mode_prompt_hint = (
                "\nNote: Protagonist is alone in this location. "
                "Evaluate risky physical/investigative/stealth actions in mechanics_check and set character_checks=[]."
            )
        elif dice_mode == "disabled":
            mode_prompt_hint = "\nNote: Dice mechanics are disabled for this turn. Set character_checks=[] and mechanics_check.requires_roll=false."
    elif dice_mode == "forced":
        mode_prompt_hint = "\nNote: Dice mechanics are forced for this turn. Identify characters facing risk/action or assign an active attempt to the primary speaker."
    elif dice_mode == "disabled":
        mode_prompt_hint = "\nNote: Dice mechanics are disabled for this turn. Set character_checks=[] and mechanics_check.requires_roll=false."

    remote_hint = ""
    if remote_characters or remote_overflow_names:
        r_lines = [f"- id='{rc.id}': {rc.name} ({rc.tagline})" for rc in remote_characters]
        overflow_line = (
            f"\nOverflow remote mentions ignored this turn (max 3): {', '.join(remote_overflow_names)}"
            if remote_overflow_names
            else ""
        )
        remote_block = "\n".join(r_lines) if r_lines else "None"
        remote_hint = (
            "\nRemote Comms Targets (Off-site — NEVER add to speaker_order or active_speaker_id; "
            "eligible ONLY for verbal/social checks in character_checks, never physical/stealth/perception room checks):\n"
            f"{remote_block}{overflow_line}"
        )

    mention_hint = ""
    if decomp and decomp.whispers:
        m_lines = []
        for w in decomp.whispers:
            pts = []
            if w.speech_parts:
                pts.append(f"Spoken Dialogue: {w.speech_parts}")
            if w.sensory_parts:
                pts.append(f"Sensory/Observation: {w.sensory_parts}")
            scope_lbl = (
                "REMOTE COMMS — off-site"
                if w.target_scope.value == "remote"
                else w.target_scope.value.upper()
            )
            m_lines.append(f"- @{w.character_name} ({scope_lbl}): {'; '.join(pts)}")
        mention_hint = (
            "\nTargeted Mentions / Whispers in this Message:\n"
            + "\n".join(m_lines)
            + "\nPrioritize mentioned characters who are present in the room for active_speaker_id and speaker_order. "
            "If sensory danger or observation is whispered to a present character, consider requiring perception/reaction checks for that character."
        )
    return mode_prompt_hint, remote_hint, mention_hint
