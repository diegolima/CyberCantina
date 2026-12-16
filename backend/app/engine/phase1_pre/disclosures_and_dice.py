"""Persona secret disclosure detection, native d20 tier classification/rolling, and speaker ordering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import random
import re
import sys

from app.engine.mentions import DecomposedUserMessage, MentionTargetScope, decompose_user_message
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, ItemInstance
from app.schemas.persona import (
    DisclosureDetectionMode,
    PersonaItemInstance,
    PersonaLoreEntry,
    PersonaRecord,
)
from app.schemas.turn import (
    CanonicalOutcomeTier,
    CharacterCheckSpec,
    CheckRole,
    DiceMode,
    DiceRollResult,
    MechanicsTrigger,
)


def _resolve_subject_secret_material(
    *,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> tuple[
    str | None,
    bool,
    list[PersonaItemInstance | ItemInstance],
    list[PersonaLoreEntry],
]:
    if subject_character is not None:
        age = subject_character.age or (persona_snapshot.age if persona_snapshot else None)
        age_secret = bool(subject_character.age_is_secret)
        if current_player_items is not None:
            items: list[PersonaItemInstance | ItemInstance] = list(current_player_items)
        elif subject_state is not None:
            items = [*subject_state.equipped, *subject_state.inventory]
        else:
            items = [*subject_character.equipped, *subject_character.inventory]
        lore = list(subject_character.lore_entries or ())
        return age, age_secret, items, lore
    if persona_snapshot is not None:
        items = (
            list(current_player_items)
            if current_player_items is not None
            else [*persona_snapshot.equipped, *persona_snapshot.inventory]
        )
        return (
            persona_snapshot.age,
            bool(persona_snapshot.age_is_secret),
            items,
            list(persona_snapshot.lore_entries or ()),
        )
    return None, False, list(current_player_items or ()), []


def detect_persona_disclosures_token_matching(
    *,
    user_message: str,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None = None,
    already_unlocked_keys: set[str] | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> list[str]:
    """Word-boundary regex & stemmed keyword matching for persona or POV actor secrets."""
    if persona_snapshot is None and subject_character is None:
        return []

    msg_lower = user_message.lower()
    already = already_unlocked_keys or set()
    disclosed: list[str] = []
    age_val, age_is_secret, items_pool, lore_pool = _resolve_subject_secret_material(
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        subject_character=subject_character,
        subject_state=subject_state,
    )

    if age_val and age_is_secret and "age" not in already:
        age_str = str(age_val).strip().lower()
        if age_str and re.search(rf"\b{re.escape(age_str)}\b", msg_lower):
            disclosed.append("age")

    for it in items_pool:
        if not it.is_secret or it.id in already or it.id in disclosed:
            continue
        kws = list(it.trigger_keywords) or [it.name.lower()]
        for kw in kws:
            kw_clean = kw.strip().lower()
            if len(kw_clean) >= 3 and re.search(rf"\b{re.escape(kw_clean)}\b", msg_lower):
                disclosed.append(it.id)
                break

    for lore in lore_pool:
        if not lore.is_secret or lore.id in already or lore.id in disclosed:
            continue
        kws = list(lore.trigger_keywords) or [lore.title.lower()]
        for kw in kws:
            kw_clean = kw.strip().lower()
            if len(kw_clean) >= 3 and re.search(rf"\b{re.escape(kw_clean)}\b", msg_lower):
                disclosed.append(lore.id)
                break

    return disclosed


def detect_persona_disclosures(
    *,
    user_message: str,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None = None,
    already_unlocked_keys: set[str] | None = None,
    present_characters_count: int = 1,
    mode: DisclosureDetectionMode = "llm_intent",
    llm_revealed_keys: list[str] | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> list[str]:
    """Resolve disclosed persona/POV keys using selected strategy and Solitary Action Guard."""
    if (persona_snapshot is None and subject_character is None) or present_characters_count <= 0:
        return []

    token_matches = detect_persona_disclosures_token_matching(
        user_message=user_message,
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        already_unlocked_keys=already_unlocked_keys,
        subject_character=subject_character,
        subject_state=subject_state,
    )
    if mode == "token_matching":
        return token_matches

    age_val, age_is_secret, items_pool, lore_pool = _resolve_subject_secret_material(
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        subject_character=subject_character,
        subject_state=subject_state,
    )
    candidate_keys: set[str] = set()
    if age_is_secret and age_val:
        candidate_keys.add("age")
    for it in items_pool:
        if it.is_secret:
            candidate_keys.add(it.id)
    for l in lore_pool:
        if l.is_secret:
            candidate_keys.add(l.id)

    llm_valid = [k for k in (llm_revealed_keys or []) if k in candidate_keys]
    if mode == "hybrid":
        return list(dict.fromkeys(token_matches + llm_valid))
    return llm_valid


def classify_outcome_tier(
    d20_raw: int,
    total: int,
    difficulty_class: int,
) -> CanonicalOutcomeTier:
    """Classify roll into 5 canonical tiers with strict natural 1 / natural 20 precedence."""
    if d20_raw == 1:
        return "Critical Failure"
    if d20_raw == 20:
        return "Critical Success"
    margin = total - difficulty_class
    if margin <= -6:
        return "Critical Failure"
    if margin <= -3:
        return "Failure with Consequences"
    if margin < 0:
        return "Simple Failure"
    if margin < 5:
        return "Clean Success"
    return "Critical Success"


def build_tier_directives(
    outcome_tier: CanonicalOutcomeTier,
    action_description: str,
    check_role: CheckRole = "active_attempt",
    character_name: str | None = None,
) -> tuple[str, str]:
    """Return (plan_directive, narrative_directive) calibrated to check_role and outcome tier."""
    name_prefix = f"{character_name}: " if character_name else ""
    desc = action_description or "action"

    if check_role == "contested_reaction":
        if outcome_tier == "Critical Failure":
            return (
                "Your defense/resistance completely collapses. Your counter-maneuver backfires with severe consequences, exposing you to critical danger, loss, or injury.",
                f"{name_prefix}Defense/reaction ({desc}) completely backfires and fails catastrophically with severe, immediate fallout.",
            )
        if outcome_tier == "Failure with Consequences":
            return (
                "You fail to hold ground or resist cleanly. You suffer moderate setback, strain, or disadvantage, though not catastrophic.",
                f"{name_prefix}Defense/reaction ({desc}) fails to hold, drawing moderate complications or resistance.",
            )
        if outcome_tier == "Simple Failure":
            return (
                "You fail to achieve the intended counter or defensive edge, but there are no immediate aggravations or extra penalties.",
                f"{name_prefix}Defense/reaction ({desc}) simply does not succeed, but without immediate aggravation.",
            )
        if outcome_tier == "Clean Success":
            return (
                "You successfully defend, resist, or hold your ground cleanly as intended.",
                f"{name_prefix}Defense/reaction ({desc}) succeeds cleanly as intended.",
            )
        return (
            "You anticipate and deflect the challenge with exceptional precision, decisively turning the tables and seizing the upper hand.",
            f"{name_prefix}Defense/reaction ({desc}) succeeds with exceptional flair, outperforming expectations and gaining a decisive advantage.",
        )

    if check_role == "scene_hazard":
        if outcome_tier == "Critical Failure":
            return (
                "The environmental hazard overwhelms you. Your reaction backfires into an immediate crisis, damage, or equipment failure.",
                f"{name_prefix}Reaction to hazard ({desc}) backfires catastrophically with severe consequences.",
            )
        if outcome_tier == "Failure with Consequences":
            return (
                "You fail to fully evade or mitigate the hazard, incurring moderate damage, delay, or complication.",
                f"{name_prefix}Reaction to hazard ({desc}) fails to mitigate the hazard, incurring moderate consequences.",
            )
        if outcome_tier == "Simple Failure":
            return (
                "You fail to overcome or bypass the hazard, but suffer no immediate escalation or extra damage.",
                f"{name_prefix}Reaction to hazard ({desc}) fails without immediate aggravation.",
            )
        if outcome_tier == "Clean Success":
            return (
                "You successfully withstand, avoid, or navigate the hazard cleanly.",
                f"{name_prefix}Reaction to hazard ({desc}) succeeds cleanly as intended.",
            )
        return (
            "You masterfully exploit the hazard or navigate it flawlessly, discovering a hidden route or tactical asset.",
            f"{name_prefix}Reaction to hazard ({desc}) outperforms expectations, turning the hazard into a tactical advantage.",
        )

    if check_role == "co_present_bystander":
        if outcome_tier == "Critical Failure":
            return (
                "You misread the situation entirely or stumble into danger, worsening the crisis or drawing hostile focus.",
                f"{name_prefix}Observation/presence ({desc}) backfires into an unexpected complication or crisis.",
            )
        if outcome_tier == "Failure with Consequences":
            return (
                "You are caught off-guard or drawn into the commotion with moderate complications.",
                f"{name_prefix}Presence ({desc}) draws moderate complications or unwanted attention.",
            )
        if outcome_tier == "Simple Failure":
            return (
                "You are momentarily distracted or fail to grasp the developing action, but suffer no immediate penalty.",
                f"{name_prefix}Presence ({desc}) yields no immediate advantage or penalty.",
            )
        if outcome_tier == "Clean Success":
            return (
                "You maintain calm awareness and remain composed as intended.",
                f"{name_prefix}Presence ({desc}) maintains steady awareness and positioning.",
            )
        return (
            "You read the scene with exceptional clarity, outperforming expectations and gaining key tactical insight.",
            f"{name_prefix}Presence ({desc}) provides exceptional foresight, outperforming expectations.",
        )

    if outcome_tier == "Critical Failure":
        return (
            "Your planned action backfires with severe consequences. You fail completely and create an immediate crisis, dangerous escalation, or costly setback. Adapt your plan to crisis control.",
            f"{name_prefix}The attempt ({desc}) fails badly and backfires with severe, immediate consequences, crisis, or costly setback.",
        )
    if outcome_tier == "Failure with Consequences":
        return (
            "You fail to achieve what you attempted, incurring moderate resistance, complications, or secondary costs. Adapt your plan to handle the setback.",
            f"{name_prefix}The attempt ({desc}) fails to achieve its objective and introduces moderate consequences, complications, or heightened resistance.",
        )
    if outcome_tier == "Simple Failure":
        return (
            "You fail to achieve what you attempted, but there are no immediate aggravations or extra penalties (the attempt simply does not work). Plan your next response accordingly.",
            f"{name_prefix}The attempt ({desc}) cleanly fails to achieve what was attempted; no immediate aggravations, complications, or penalties.",
        )
    if outcome_tier == "Clean Success":
        return (
            "You successfully achieve what you are attempting cleanly as intended. Plan your dialogue and action to capitalize on this success.",
            f"{name_prefix}The attempt ({desc}) succeeds cleanly and effectively as intended.",
        )
    return (
        "You succeed beyond expectations, outperforming what you attempted and securing an extra tactical advantage, discovery, or opening.",
        f"{name_prefix}The attempt ({desc}) succeeds exceptionally, outperforming expectations and securing a distinct tactical or narrative advantage.",
    )


def resolve_dice_check(
    trigger: MechanicsTrigger | CharacterCheckSpec,
    manual_override: int | None = None,
    *,
    character_id: str | None = None,
    character_name: str | None = None,
    check_role: CheckRole = "active_attempt",
    rng: random.Random | None = None,
) -> DiceRollResult:
    """Execute a native d20 check and translate it into plan and narrative directives."""
    facade = sys.modules.get("app.engine.phase1_pre")
    facade_rng = getattr(facade, "random", random) if facade is not None else random
    r = rng or facade_rng
    d20_raw = manual_override if manual_override is not None else r.randint(1, 20)
    total = d20_raw + trigger.relevant_modifier
    dc = trigger.difficulty_class

    role = getattr(trigger, "check_role", check_role)
    char_id = getattr(trigger, "character_id", character_id)

    outcome_tier = classify_outcome_tier(d20_raw, total, dc)
    plan_directive, narrative_directive = build_tier_directives(
        outcome_tier,
        trigger.action_description,
        check_role=role,
        character_name=character_name,
    )

    return DiceRollResult(
        character_id=char_id,
        character_name=character_name,
        check_role=role,
        is_manual_override=manual_override is not None,
        action_description=trigger.action_description,
        skill_or_approach=trigger.skill_or_approach,
        d20_raw=d20_raw,
        modifier=trigger.relevant_modifier,
        total=total,
        difficulty_class=dc,
        outcome_tier=outcome_tier,
        plan_directive=plan_directive,
        narrative_directive=narrative_directive,
    )


_PLAYER_SOCIAL_CONTEST_RE = re.compile(
    r"\b(?:"
    r"persuad\w*|convinc\w*|bluff\w*|deceiv\w*|deception|intimidat\w*|coerc\w*"
    r"|interrogat\w*|negotiat\w*|bargain\w*|haggl\w*|charm\w*|seduc\w*|coax\w*"
    r"|plead\w*|manipulat\w*|smooth[- ]talk\w*|fast[- ]talk\w*|sweet[- ]talk\w*"
    r"|lie\s+to|lying\s+to|social\s*/\s*persuasion|diplomacy"
    r")\b",
    re.I,
)


def _infer_fallback_check_role(
    user_message: str,
    fallback_trigger: MechanicsTrigger,
) -> CheckRole:
    """Infer contested_reaction on player-directed social persuasion/bluff outside /party commands."""
    if user_message.lstrip().lower().startswith("/party"):
        return "active_attempt"
    haystack = "\n".join(
        part
        for part in (
            user_message,
            fallback_trigger.skill_or_approach or "",
            fallback_trigger.action_description or "",
        )
        if part
    )
    if _PLAYER_SOCIAL_CONTEST_RE.search(haystack):
        return "contested_reaction"
    return "active_attempt"


_PHYSICAL_OR_LOCAL_CHECK_STEMS: tuple[str, ...] = (
    "combat",
    "attack",
    "strike",
    "shoot",
    "fight",
    "melee",
    "stealth",
    "sneak",
    "lock",
    "pickpocket",
    "sleight",
    "infiltrat",
    "athletic",
    "acrobatic",
    "climb",
    "swim",
    "dodge",
    "grapple",
    "intrusion",
    "breach",
    "perception",
    "investigat",
    "search",
)
_VERBAL_SOCIAL_CHECK_STEMS: tuple[str, ...] = (
    "social",
    "persua",
    "decept",
    "deceiv",
    "bluff",
    "intimidat",
    "negotiat",
    "diploma",
    "charisma",
    "charm",
    "bargain",
    "interrogat",
    "coerc",
    "convinc",
    "lying",
    "rhetoric",
    "empath",
    "insight",
    "bribe",
    "threat",
    "reassur",
    "appeal",
    "plead",
    "composure",
    "manipulat",
    "flatter",
    "verbal",
    "haggl",
    "seduc",
)
_PHYSICAL_OR_LOCAL_WORD_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(s) for s in _PHYSICAL_OR_LOCAL_CHECK_STEMS) + r")"
)


def is_verbal_social_skill(
    skill_or_approach: str | None,
    action_description: str | None = None,
) -> bool:
    """Return True strictly for verbal/social d20 checks eligible over remote comms."""
    skill = (skill_or_approach or "").strip().lower()
    desc = (action_description or "").strip().lower()
    if skill == "social":
        return True
    if skill and skill not in {"general", "social"}:
        if any(stem in skill for stem in _PHYSICAL_OR_LOCAL_CHECK_STEMS):
            return False
        if any(stem in skill for stem in _VERBAL_SOCIAL_CHECK_STEMS) or bool(
            re.search(r"\blie\b", skill)
        ):
            return True
        if skill not in {"check", "reaction", "contested reaction"}:
            return False
    combined = f"{skill} {desc}".strip()
    if not combined:
        return False
    if _PHYSICAL_OR_LOCAL_WORD_RE.search(combined):
        return False
    return any(stem in combined for stem in _VERBAL_SOCIAL_CHECK_STEMS) or bool(
        re.search(r"\blie\b", combined)
    )


def _resolve_explicit_remote_checks(
    remote_characters: Sequence[CharacterRecord],
    results: dict[str, DiceRollResult],
    *,
    spec_by_char: dict[str, CharacterCheckSpec],
    manual_override: int | None,
    rng: random.Random | None,
) -> None:
    """Resolve explicit requires_roll=True specs for remote comms targets only."""
    for rc in remote_characters:
        if rc.id in results:
            continue
        spec = spec_by_char.get(rc.id)
        if spec and spec.requires_roll:
            results[rc.id] = resolve_dice_check(
                spec,
                manual_override=manual_override,
                character_id=rc.id,
                character_name=rc.name,
                rng=rng,
            )


def _resolve_forced_dice_checks(
    present_characters: list[CharacterRecord],
    results: dict[str, DiceRollResult],
    *,
    spec_by_char: dict[str, CharacterCheckSpec],
    chars_by_id: dict[str, CharacterRecord],
    fallback_trigger: MechanicsTrigger,
    fallback_check_role: CheckRole,
    effective_speaker_id: str | None,
    manual_override: int | None,
    rng: random.Random | None,
    remote_characters: Sequence[CharacterRecord] = (),
) -> dict[str, DiceRollResult]:
    if manual_override is not None:
        for char in present_characters:
            if char.id in results:
                continue
            spec = spec_by_char.get(char.id)
            if spec and spec.requires_roll:
                results[char.id] = resolve_dice_check(
                    spec,
                    manual_override=manual_override,
                    character_id=char.id,
                    character_name=char.name,
                    rng=rng,
                )
            elif spec:
                forced_spec = spec.model_copy(
                    update={
                        "requires_roll": True,
                        "action_description": spec.action_description or f"{char.name} acts under pressure",
                    }
                )
                results[char.id] = resolve_dice_check(
                    forced_spec,
                    manual_override=manual_override,
                    character_id=char.id,
                    character_name=char.name,
                    rng=rng,
                )
            else:
                is_speaker = char.id == effective_speaker_id
                role: CheckRole = fallback_check_role if is_speaker else "co_present_bystander"
                default_speaker_desc = (
                    f"{char.name} resists or evaluates the player's attempt"
                    if fallback_check_role == "contested_reaction"
                    else f"{char.name} acts under pressure"
                )
                desc = (
                    fallback_trigger.action_description
                    if is_speaker and fallback_trigger.action_description
                    else (default_speaker_desc if is_speaker else f"{char.name} observes the situation")
                )
                mod = fallback_trigger.relevant_modifier if is_speaker else 0
                synth_spec = CharacterCheckSpec(
                    character_id=char.id,
                    requires_roll=True,
                    check_role=role,
                    action_description=desc,
                    skill_or_approach=fallback_trigger.skill_or_approach if is_speaker else "Composure",
                    difficulty_class=fallback_trigger.difficulty_class,
                    relevant_modifier=mod,
                )
                results[char.id] = resolve_dice_check(
                    synth_spec,
                    manual_override=manual_override,
                    character_id=char.id,
                    character_name=char.name,
                    rng=rng,
                )
        _resolve_explicit_remote_checks(
            remote_characters,
            results,
            spec_by_char=spec_by_char,
            manual_override=manual_override if not present_characters else None,
            rng=rng,
        )
        return results

    for char in present_characters:
        if char.id in results:
            continue
        spec = spec_by_char.get(char.id)
        if spec and spec.requires_roll:
            results[char.id] = resolve_dice_check(
                spec,
                manual_override=None,
                character_id=char.id,
                character_name=char.name,
                rng=rng,
            )

    if not results and effective_speaker_id and effective_speaker_id in chars_by_id:
        char = chars_by_id[effective_speaker_id]
        spec = spec_by_char.get(char.id)
        default_speaker_desc = (
            f"{char.name} resists or evaluates the player's attempt"
            if fallback_check_role == "contested_reaction"
            else f"{char.name} acts/responds in the scene"
        )
        if spec:
            forced_spec = spec.model_copy(
                update={
                    "requires_roll": True,
                    "check_role": spec.check_role or fallback_check_role,
                    "action_description": spec.action_description or default_speaker_desc,
                }
            )
        else:
            forced_spec = CharacterCheckSpec(
                character_id=char.id,
                requires_roll=True,
                check_role=fallback_check_role,
                action_description=fallback_trigger.action_description or default_speaker_desc,
                skill_or_approach=fallback_trigger.skill_or_approach or "General",
                difficulty_class=fallback_trigger.difficulty_class,
                relevant_modifier=fallback_trigger.relevant_modifier,
            )
        results[char.id] = resolve_dice_check(
            forced_spec,
            manual_override=None,
            character_id=char.id,
            character_name=char.name,
            rng=rng,
        )

    _resolve_explicit_remote_checks(
        remote_characters,
        results,
        spec_by_char=spec_by_char,
        manual_override=None,
        rng=rng,
    )
    return results


def resolve_character_dice_checks(
    present_characters: list[CharacterRecord],
    *,
    character_checks: list[CharacterCheckSpec],
    fallback_trigger: MechanicsTrigger,
    user_message: str,
    dice_mode: DiceMode = "auto",
    manual_override: int | None = None,
    active_speaker_id: str | None = None,
    rng: random.Random | None = None,
    gate_specs: Mapping[str, CharacterCheckSpec] | None = None,
    remote_characters: Sequence[CharacterRecord] = (),
) -> dict[str, DiceRollResult]:
    """Resolve individual d20 checks for characters present in active location."""
    if dice_mode == "disabled":
        return {}
    if manual_override is not None:
        dice_mode = "forced"

    # Keep import function-local to avoid circular import (`choices` -> `classify_outcome_tier`).
    from app.engine.choices import build_gate_directives

    results: dict[str, DiceRollResult] = {}
    spec_by_char = {c.character_id: c for c in character_checks}
    chars_by_id = {c.id: c for c in present_characters}
    effective_speaker_id = active_speaker_id or (present_characters[0].id if present_characters else None)
    active_gate_specs = gate_specs or {}
    fallback_check_role = _infer_fallback_check_role(user_message, fallback_trigger)

    for char in present_characters:
        if char.id in active_gate_specs:
            g_spec = active_gate_specs[char.id]
            roll = resolve_dice_check(
                g_spec,
                manual_override=manual_override,
                character_id=char.id,
                character_name=char.name,
                rng=rng,
            )
            roll.is_choice_gate = True
            p_dir, n_dir = build_gate_directives(char.name, roll.outcome_tier)
            roll.plan_directive = p_dir
            roll.narrative_directive = n_dir
            results[char.id] = roll

    if dice_mode == "forced":
        return _resolve_forced_dice_checks(
            present_characters,
            results,
            spec_by_char=spec_by_char,
            chars_by_id=chars_by_id,
            fallback_trigger=fallback_trigger,
            fallback_check_role=fallback_check_role,
            effective_speaker_id=effective_speaker_id,
            manual_override=manual_override,
            rng=rng,
            remote_characters=remote_characters,
        )

    for char in present_characters:
        if char.id in results:
            continue
        spec = spec_by_char.get(char.id)
        if spec and spec.requires_roll:
            results[char.id] = resolve_dice_check(
                spec,
                manual_override=manual_override,
                character_id=char.id,
                character_name=char.name,
                rng=rng,
            )

    if not results and fallback_trigger.requires_roll and effective_speaker_id and effective_speaker_id in chars_by_id:
        char = chars_by_id[effective_speaker_id]
        default_speaker_desc = (
            f"{char.name} resists or evaluates the player's attempt"
            if fallback_check_role == "contested_reaction"
            else f"{char.name} acts/responds in the scene"
        )
        synth_spec = CharacterCheckSpec(
            character_id=char.id,
            requires_roll=True,
            check_role=fallback_check_role,
            action_description=fallback_trigger.action_description or default_speaker_desc,
            skill_or_approach=fallback_trigger.skill_or_approach,
            difficulty_class=fallback_trigger.difficulty_class,
            relevant_modifier=fallback_trigger.relevant_modifier,
        )
        results[char.id] = resolve_dice_check(
            synth_spec,
            manual_override=manual_override,
            character_id=char.id,
            character_name=char.name,
            rng=rng,
        )

    _resolve_explicit_remote_checks(
        remote_characters,
        results,
        spec_by_char=spec_by_char,
        manual_override=manual_override if not present_characters else None,
        rng=rng,
    )
    return results


def select_speaker_order(
    user_message: str,
    present_characters: list[CharacterRecord],
    previous_speaker_id: str | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
) -> list[str]:
    """Order speakers present at active_location by direct address, topic relevance, or turn rotation."""
    if not present_characters:
        return []
    if len(present_characters) == 1:
        return [present_characters[0].id]

    decomp = (
        decomposed_message
        if decomposed_message is not None
        else decompose_user_message(user_message, present_characters)
    )

    msg_lower = user_message.lower()
    named_scores: dict[str, int] = {}
    topic_scores: dict[str, int] = {}

    for char in present_characters:
        score = 0
        if decomp:
            w = decomp.whispers_by_character_id.get(char.id)
            if w and w.target_scope == MentionTargetScope.LOCAL:
                score = 200 if w.speech_parts else 150

        name_lower = char.name.lower()
        first_name = name_lower.split()[0] if name_lower.split() else name_lower
        if score == 0:
            if name_lower in msg_lower or (
                len(first_name) >= 3 and re.search(rf"\b{re.escape(first_name)}\b", msg_lower)
            ):
                score = 100

        named_scores[char.id] = score

        kw_hits = 0
        for shard in char.memory_shards:
            for kw in shard.keywords:
                if len(kw) >= 3 and kw.lower() in msg_lower:
                    kw_hits += 2
        for word in re.findall(r"[a-z0-9]{4,}", char.tagline.lower()):
            if word in msg_lower:
                kw_hits += 1
        topic_scores[char.id] = kw_hits

    if any(v > 0 for v in named_scores.values()) or any(v > 0 for v in topic_scores.values()):
        ordered = sorted(
            present_characters,
            key=lambda c: (named_scores[c.id], topic_scores[c.id]),
            reverse=True,
        )
        return [c.id for c in ordered]

    ids = [c.id for c in present_characters]
    if previous_speaker_id in ids:
        idx = ids.index(previous_speaker_id)
        return ids[idx + 1 :] + ids[: idx + 1]
    return ids
