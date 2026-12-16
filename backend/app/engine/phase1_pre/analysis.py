"""Async LLM Phase 1 Pre-Turn Analysis orchestration, speaker normalization, and choice resolution."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import inspect
import random
import sys
from typing import Any

from app.config import ModelProfile, ModelRoutingRule, settings
from app.engine.affective_engine import (
    describe_trust_tier,
    ensure_snapshot_care_state,
    seed_initial_care_state,
)
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.mentions import DecomposedUserMessage, decompose_user_message
from app.engine.model_router import format_routing_rules_prompt_block, get_llm_scorable_rules
from app.engine.phase1_pre.disclosures_and_dice import (
    detect_persona_disclosures,
    is_verbal_social_skill,
    resolve_character_dice_checks,
    resolve_dice_check,
    select_speaker_order,
)
from app.engine.phase1_pre.heuristics import (
    PHASE1_KNOWN_ENTITIES_LIMIT,
    _build_heuristic_llm_output,
    _build_persona_manifest_hint,
    _build_phase1_mode_and_remote_hints,
    _normalize_party_invite_rolls,
)
from app.engine.phase1_pre.threshold import format_phase1_threshold_candidates
from app.engine.spatial_access import format_phase1_neighbor_summary
from app.engine.spatial_geometry import (
    CandidateKnownLocation,
    format_candidate_known_locations_block,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import get_default_prompt, render_template
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
    format_item_names,
)
from app.schemas.party import PartyActionSpec
from app.schemas.persona import (
    DisclosureDetectionMode,
    PersonaItemInstance,
    PersonaRecord,
)
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.turn import (
    DEFAULT_GATE_DC,
    CharacterCheckSpec,
    CharacterChoiceSet,
    DiceMode,
    MechanicsTrigger,
    PreTurnAnalysis,
    PreTurnLLMOutput,
    PreTurnWithRoutingLLMOutput,
)
from app.schemas.world import LocationNode, NeighborLocationView


def _build_phase1_present_desc(
    room_chars: list[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot] | None,
    *,
    empty_label: str = "None (protagonist is alone in this location)",
    primary_target_id: str | None = None,
) -> str:
    if not room_chars:
        return empty_label
    eff_primary = (primary_target_id or "").strip() or "user"
    lines: list[str] = []
    for c in room_chars:
        c_st = (character_states or {}).get(c.id)
        eq_names = format_item_names(c_st.equipped if c_st is not None else c.equipped)
        inv_names = format_item_names(c_st.inventory if c_st is not None else c.inventory)
        gear_str = f" | Equipped: {', '.join(eq_names)}" if eq_names else ""
        if inv_names:
            gear_str += f" | Carried: {', '.join(inv_names)}"
        c_care = (
            ensure_snapshot_care_state(c_st, c.baseline_psyche, primary_target_id=eff_primary)
            if c_st is not None
            else seed_initial_care_state(c.baseline_psyche, primary_target_id=eff_primary)
        )
        user_edge = c_care.relations.get(eff_primary) or c_care.relations.get("user")
        disp_str = ""
        if user_edge is not None:
            disp_parts = [f"Trust={describe_trust_tier(user_edge.trust)}"]
            if user_edge.grievance >= 0.60:
                disp_parts.append("Grievance=High")
            elif user_edge.grievance >= 0.35:
                disp_parts.append("Grievance=Moderate")
            elif user_edge.grievance >= 0.15:
                disp_parts.append("Grievance=Mild")
            disp_str = f" | Disposition toward player: {', '.join(disp_parts)}"
        lines.append(f"- id='{c.id}': {c.name} ({c.tagline}){gear_str}{disp_str}")
    return "\n".join(lines)


def _build_phase1_hints_and_user_prompt(
    *,
    user_message: str,
    character: CharacterRecord | None,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    known_entities: list[str],
    dice_mode: DiceMode,
    is_solo: bool,
    room_chars: list[CharacterRecord],
    previous_speaker_id: str | None,
    character_states: dict[str, CharacterStateSnapshot] | None,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None,
    decomp: DecomposedUserMessage | None,
    party_action: PartyActionSpec | None,
    other_known_locations: list[CandidateKnownLocation] | None,
    recent_turns_excerpt: str,
    scene_flags: Sequence[str],
    scorable_routing_rules: list[ModelRoutingRule],
    remote_characters: Sequence[CharacterRecord] = (),
    remote_overflow_names: Sequence[str] = (),
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
    waiting_visitors: Sequence[tuple[str, str, list[str]]] = (),
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
    primary_target_id: str | None = None,
) -> str:
    p1_items: Sequence[ItemInstance | PersonaItemInstance] = (
        current_player_items if current_player_items is not None
        else (
            [*subject_state.equipped, *subject_state.inventory] if subject_state is not None
            else ([*persona_snapshot.equipped, *persona_snapshot.inventory] if persona_snapshot else ())
        )
    )
    neighbor_desc = format_phase1_neighbor_summary(
        neighbors, active_location_id=active_location.id,
        edge_block_overrides=edge_block_overrides, player_items=p1_items,
        player_bypass_blocked_links=player_bypass_blocked_links,
        escort_items=escort_items, escort_bypass_links=escort_bypass_links,
    )
    library_room_chars = [c for c in room_chars if c.character_scope != "world_bundled"]
    bundled_room_chars = [c for c in room_chars if c.character_scope == "world_bundled"]
    present_desc = _build_phase1_present_desc(
        library_room_chars, character_states,
        empty_label=("None (only background locals are present)" if bundled_room_chars else "None (protagonist is alone in this location)"),
        primary_target_id=primary_target_id,
    )
    bundled_block = ""
    if bundled_room_chars:
        bundled_lines = [
            f"- id='{bc.id}': {bc.name}"
            + (f" — {bc.tagline}" if bc.tagline else "")
            + (f" [aliases: {', '.join(bc.address_aliases)}]" if bc.address_aliases else "")
            for bc in bundled_room_chars
        ]
        bundled_block = (
            f"\nBackground Locals Present ({active_location.name} — include in active_speaker_id/speaker_order/character_checks ONLY if directly engaged or affected):\n"
            + "\n".join(bundled_lines)
        )
    mode_prompt_hint, remote_hint, mention_hint = _build_phase1_mode_and_remote_hints(
        is_solo=is_solo,
        dice_mode=dice_mode,
        remote_characters=remote_characters,
        remote_overflow_names=remote_overflow_names,
        decomp=decomp,
    )

    threshold_hint = format_phase1_threshold_candidates(
        neighbors,
        active_location_id=active_location.id,
        edge_block_overrides=edge_block_overrides,
        player_items=p1_items,
        player_bypass_blocked_links=player_bypass_blocked_links,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass_links,
        waiting_visitors=waiting_visitors,
    )
    persona_prompt_hint = _build_persona_manifest_hint(
        persona_snapshot, current_player_items,
        subject_character=subject_character, subject_state=subject_state,
    )

    party_action_hint = ""
    if party_action is not None:
        name_lookup_p1 = {c.id: c.name for c in room_chars}
        target_names_p1 = ", ".join(name_lookup_p1.get(tid, tid) for tid in party_action.target_character_ids)
        if party_action.kind == "invite":
            party_action_hint = (
                f"\nParty Action: Player is inviting character(s) [{target_names_p1}] to join a traveling party. "
                "Set spatial_intent='stay'. You MAY assign a Social / Persuasion check in character_checks for invited "
                "target(s) when persuasion/leverage is contested (unless dice_mode is disabled), and prioritize them in speaker_order. "
                "POLARITY: Any persuasion check measures the PLAYER'S persuasion pitch toward the invited character "
                "(use check_role='active_attempt', skill_or_approach='Social / Persuasion', "
                "action_description='Player persuading <Name> to join the party')—where Success means the player's pitch persuaded well, "
                "and Failure means the player's pitch fell flat or backfired."
            )
        else:
            party_action_hint = (
                f"\nParty Action ({party_action.kind}): Unilateral party membership change"
                f"{f' affecting [{target_names_p1}]' if target_names_p1 else ''}. "
                "Set spatial_intent='stay'."
            )

    other_known_block = (
        f"\nOther Known Locations (not directly linked):\n{format_candidate_known_locations_block(other_known_locations, include_ids=False)}"
        if other_known_locations
        else ""
    )
    routing_prompt_block = ""
    if scorable_routing_rules:
        rules_lines = format_routing_rules_prompt_block(scorable_routing_rules)
        flags_line = f"\nActive Scene Flags: {', '.join(scene_flags[:10])}" if scene_flags else ""
        excerpt_line = (
            f"\nRecent Turns Excerpt (for situational continuity):\n{recent_turns_excerpt.strip()}"
            if recent_turns_excerpt.strip()
            else ""
        )
        routing_prompt_block = (
            f"\n\nSituational Model Routing Classification:{flags_line}{excerpt_line}\n"
            f"Score each rule below (0.0=unrelated, 0.7+=clear match, 0.9+=direct match) in `routing_scores` "
            f"(with exact `rule_id`, `confidence`, and brief neutral `reason`):\n{rules_lines}"
        )

    return (
        f"Characters Present in Room ({active_location.name}):\n{present_desc}{bundled_block}\n"
        f"Previous Turn Speaker ID: {previous_speaker_id or ('__solo__' if (is_solo or character is None) else character.id)}\n"
        f"Current Location: {active_location.name} ({active_location.summary})\n"
        f"Adjacent Exits: {neighbor_desc}{threshold_hint}{other_known_block}\n"
        f"Known Entities/Lore Keywords: {', '.join(known_entities[:PHASE1_KNOWN_ENTITIES_LIMIT])}\n"
        f"{mode_prompt_hint}{remote_hint}{party_action_hint}{persona_prompt_hint}{mention_hint}{routing_prompt_block}\n\n"
        f"User Message:\n{user_message}"
    )


def _normalize_phase1_speakers(
    analysis: PreTurnAnalysis,
    *,
    is_solo: bool,
    character: CharacterRecord | None,
    room_chars: list[CharacterRecord],
    room_char_ids: set[str],
    fallback_order: list[str],
    party_action: PartyActionSpec | None,
    message_is_synthetic: bool,
    character_choices: Mapping[str, CharacterChoiceSet] | None,
    remote_chars: Sequence[CharacterRecord] = (),
) -> None:
    remote_ids = {c.id for c in remote_chars} - room_char_ids
    validated_remote_checks = [
        c
        for c in analysis.character_checks
        if c.character_id in remote_ids
        and c.requires_roll
        and is_verbal_social_skill(c.skill_or_approach, c.action_description)
    ]
    if is_solo:
        analysis.speaker_order = []
        analysis.active_speaker_id = "__solo__"
        analysis.character_checks = validated_remote_checks
        return

    local_checks = [c for c in analysis.character_checks if c.character_id in room_char_ids]
    analysis.character_checks = [*local_checks, *validated_remote_checks]

    valid_order = [cid for cid in analysis.speaker_order if cid in room_char_ids]
    for cid in fallback_order:
        if cid not in valid_order:
            valid_order.append(cid)
    analysis.speaker_order = valid_order
    if analysis.active_speaker_id not in room_char_ids:
        analysis.active_speaker_id = (
            valid_order[0]
            if valid_order
            else (character.id if character is not None else "__solo__")
        )
    elif valid_order and valid_order[0] != analysis.active_speaker_id:
        analysis.speaker_order = [analysis.active_speaker_id] + [
            cid for cid in valid_order if cid != analysis.active_speaker_id
        ]

    if party_action and party_action.target_character_ids:
        target_ids = [tid for tid in party_action.target_character_ids if tid in room_char_ids]
        if target_ids:
            if analysis.active_speaker_id not in target_ids:
                analysis.active_speaker_id = target_ids[0]
            analysis.speaker_order = target_ids + [
                cid for cid in analysis.speaker_order if cid not in target_ids
            ]

    if message_is_synthetic and character_choices:
        target_ids = [c.id for c in room_chars if c.id in character_choices]
        if target_ids and analysis.active_speaker_id not in character_choices:
            first_target = target_ids[0]
            analysis.active_speaker_id = first_target
            if first_target in analysis.speaker_order:
                analysis.speaker_order = [first_target] + [
                    cid for cid in analysis.speaker_order if cid != first_target
                ]


def _resolve_solo_phase1_dice(
    analysis: PreTurnAnalysis,
    *,
    user_message: str,
    protagonist_label: str,
    dice_mode: DiceMode,
    manual_dice_override: int | None,
    rng: random.Random | None,
    remote_chars: Sequence[CharacterRecord],
) -> None:
    analysis.character_rolls = {}
    solo_trigger = analysis.mechanics_check
    if dice_mode == "forced" and not solo_trigger.requires_roll:
        solo_trigger = solo_trigger.model_copy(
            update={
                "requires_roll": True,
                "action_description": solo_trigger.action_description
                or f"Protagonist attempts: {user_message[:70].strip()}",
            }
        )
        analysis.mechanics_check = solo_trigger
    if dice_mode == "forced" or solo_trigger.requires_roll:
        analysis.resolved_roll = resolve_dice_check(
            solo_trigger,
            manual_override=manual_dice_override if dice_mode == "forced" else None,
            character_id="__solo__",
            character_name=protagonist_label,
            rng=rng,
        )
    else:
        analysis.resolved_roll = None
    if remote_chars and analysis.character_checks:
        analysis.character_rolls = resolve_character_dice_checks(
            [],
            character_checks=analysis.character_checks,
            fallback_trigger=MechanicsTrigger(requires_roll=False),
            user_message=user_message,
            dice_mode=dice_mode,
            manual_override=(
                manual_dice_override
                if (dice_mode == "forced" and analysis.resolved_roll is None)
                else None
            ),
            active_speaker_id=None,
            rng=rng,
            gate_specs=None,
            remote_characters=remote_chars,
        )


def _resolve_phase1_dice_and_choices(
    analysis: PreTurnAnalysis,
    *,
    user_message: str,
    character: CharacterRecord | None,
    active_location: LocationNode,
    room_chars: list[CharacterRecord],
    is_solo: bool,
    dice_mode: DiceMode,
    original_dice_mode: DiceMode,
    dice_mode_promoted: bool,
    manual_dice_override: int | None,
    is_search_action: bool,
    search_focus: str | None,
    persona_snapshot: PersonaRecord | None,
    rng: random.Random | None,
    character_choices: Mapping[str, CharacterChoiceSet] | None,
    party_action: PartyActionSpec | None,
    remote_chars: Sequence[CharacterRecord] = (),
    subject_character: CharacterRecord | None = None,
) -> None:
    gate_specs: dict[str, CharacterCheckSpec] = {}
    if character_choices:
        # Keep imports function-local to avoid circular import (`choices` -> `classify_outcome_tier`).
        from app.engine.choices import build_gate_check_spec

        for c in room_chars:
            c_set = character_choices.get(c.id)
            if c_set and c_set.has_gates:
                gate_specs[c.id] = build_gate_check_spec(c, c_set)

    analysis.dice_mode = dice_mode
    analysis.manual_dice_value = manual_dice_override if dice_mode == "forced" else None
    analysis.is_search_action = bool(is_search_action)
    analysis.search_focus = search_focus.strip() if (search_focus and search_focus.strip()) else None
    analysis.roll_was_pinned = bool(original_dice_mode == "forced" and manual_dice_override is not None)

    is_subj_char = subject_character is not None and (
        persona_snapshot is None or subject_character.character_scope != "campaign_persona"
    )
    protagonist_label = (
        (subject_character.name.strip() or "Protagonist")
        if is_subj_char and subject_character is not None
        else ((persona_snapshot.name.strip() if persona_snapshot and persona_snapshot.name else "") or "Protagonist")
    )

    if is_search_action:
        if dice_mode == "auto":
            dice_mode = "forced"
            analysis.dice_mode = "forced"
            dice_mode_promoted = True
        search_desc = (
            f"Search: {analysis.search_focus}"
            if analysis.search_focus
            else f"Search {active_location.name}"
        )
        search_trigger = MechanicsTrigger(
            requires_roll=True,
            action_description=search_desc[:120],
            skill_or_approach="Perception / Investigation",
            difficulty_class=DEFAULT_GATE_DC,
            relevant_modifier=1,
        )
        analysis.mechanics_check = search_trigger
        analysis.character_checks = []
        analysis.character_rolls = {}
        analysis.resolved_roll = resolve_dice_check(
            search_trigger,
            manual_override=manual_dice_override if original_dice_mode == "forced" else None,
            character_id="__solo__" if is_solo else "__player__",
            character_name=protagonist_label,
            rng=rng,
        )
    elif dice_mode == "disabled":
        analysis.character_rolls = {}
        analysis.resolved_roll = None
        analysis.mechanics_check.requires_roll = False
        for c in analysis.character_checks:
            c.requires_roll = False
    elif is_solo:
        _resolve_solo_phase1_dice(
            analysis,
            user_message=user_message,
            protagonist_label=protagonist_label,
            dice_mode=dice_mode,
            manual_dice_override=manual_dice_override,
            rng=rng,
            remote_chars=remote_chars,
        )
    else:
        character_rolls = resolve_character_dice_checks(
            room_chars,
            character_checks=analysis.character_checks,
            fallback_trigger=analysis.mechanics_check,
            user_message=user_message,
            dice_mode=dice_mode,
            manual_override=manual_dice_override,
            active_speaker_id=analysis.active_speaker_id,
            rng=rng,
            gate_specs=gate_specs,
            remote_characters=remote_chars,
        )
        _normalize_party_invite_rolls(
            character_rolls,
            party_action=party_action,
            persona_snapshot=persona_snapshot,
            player_name=(subject_character.name if is_subj_char and subject_character is not None else None),
        )
        analysis.character_rolls = character_rolls
        room_char_id_set = {c.id for c in room_chars}
        if character_rolls:
            analysis.resolved_roll = (
                character_rolls.get(analysis.active_speaker_id)
                or (
                    character_rolls.get(character.id)
                    if character is not None and character.id in room_char_id_set and character.id in character_rolls
                    else None
                )
                or next((r for cid, r in character_rolls.items() if cid in room_char_id_set), None)
            )
        else:
            analysis.resolved_roll = None

    if character_choices:
        from app.engine.choices import resolve_choice_set

        for c in room_chars:
            c_set = character_choices.get(c.id)
            if c_set:
                c_roll = analysis.character_rolls.get(c.id)
                c_tier = c_roll.outcome_tier if c_roll else None
                analysis.choice_resolutions[c.id] = resolve_choice_set(c.id, c_set, c_tier)
                analysis.character_choices[c.id] = c_set

    analysis.dice_mode_promoted = dice_mode_promoted


async def _invoke_phase1_llm_or_heuristic(
    *,
    system_prompt: str,
    user_prompt: str,
    schema_cls: type[PreTurnLLMOutput],
    clerk_prof: ModelProfile,
    user_message: str,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    known_entities: list[str],
    room_chars: list[CharacterRecord],
    previous_speaker_id: str | None,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None,
    already_unlocked_keys: set[str] | None,
    decomp: DecomposedUserMessage | None,
    party_action: PartyActionSpec | None,
    other_known_locations: list[CandidateKnownLocation] | None,
    remote_characters: Sequence[CharacterRecord] = (),
    edge_block_overrides: Mapping[str, bool] | None = None,
    waiting_visitors: Sequence[tuple[str, str, list[str]]] = (),
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> tuple[PreTurnLLMOutput, PreTurnAnalysis]:
    facade = sys.modules.get("app.engine.phase1_pre")
    active_llm = getattr(facade, "llm_client", llm_client) if facade is not None else llm_client
    try:
        with telemetry_phase_scope("phase1_pre", "Pre-Turn Analysis"):
            p1_call_kwargs: dict[str, Any] = {"profile": clerk_prof}
            try:
                sig = inspect.signature(active_llm.complete_structured)
                has_varkw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
                if has_varkw or "disable_reasoning" in sig.parameters:
                    p1_call_kwargs["disable_reasoning"] = True
            except (ValueError, TypeError):
                pass
            raw_output = await active_llm.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                schema_cls,
                **p1_call_kwargs,
            )
        return raw_output, PreTurnAnalysis(**raw_output.model_dump())
    except ContentFilterBlockedError:
        raise
    except Exception:
        if not settings.allow_offline_fallback:
            raise
        raw_output = _build_heuristic_llm_output(
            user_message=user_message,
            active_location=active_location,
            neighbors=neighbors,
            known_entities=known_entities,
            present_characters=room_chars,
            previous_speaker_id=previous_speaker_id,
            persona_snapshot=persona_snapshot,
            current_player_items=current_player_items,
            already_unlocked_keys=already_unlocked_keys,
            decomposed_message=decomp,
            party_action=party_action,
            other_known_locations=other_known_locations,
            remote_characters=remote_characters,
            edge_block_overrides=edge_block_overrides,
            waiting_visitors=waiting_visitors,
            subject_character=subject_character,
            subject_state=subject_state,
        )
        return raw_output, PreTurnAnalysis(**raw_output.model_dump())


def _finalize_phase1_pre_analysis(
    analysis: PreTurnAnalysis,
    *,
    raw_output: PreTurnLLMOutput,
    user_message: str,
    character: CharacterRecord | None,
    active_location: LocationNode,
    room_chars: list[CharacterRecord],
    room_char_ids: set[str],
    remote_chars: Sequence[CharacterRecord],
    remote_overflow_names: Sequence[str],
    fallback_order: list[str],
    is_solo: bool,
    dice_mode: DiceMode,
    original_dice_mode: DiceMode,
    dice_mode_promoted: bool,
    manual_dice_override: int | None,
    is_search_action: bool,
    search_focus: str | None,
    persona_snapshot: PersonaRecord | None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None,
    disclosure_detection_mode: DisclosureDetectionMode,
    already_unlocked_keys: set[str] | None,
    present_characters_count: int,
    rng: random.Random | None,
    character_choices: Mapping[str, CharacterChoiceSet] | None,
    party_action: PartyActionSpec | None,
    message_is_synthetic: bool,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> PreTurnAnalysis:
    analysis.party_action = party_action
    if party_action is not None:
        analysis.spatial_intent = "stay"
        analysis.target_location_hint = None

    analysis.revealed_persona_keys = detect_persona_disclosures(
        user_message=user_message,
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        already_unlocked_keys=already_unlocked_keys,
        present_characters_count=present_characters_count,
        mode=disclosure_detection_mode,
        llm_revealed_keys=raw_output.revealed_persona_keys,
        subject_character=subject_character,
        subject_state=subject_state,
    )
    bundled_ids = {c.id for c in room_chars if c.character_scope == "world_bundled"}
    raw_selected_bundled: list[str] = []
    for cand in (
        raw_output.active_speaker_id,
        *(raw_output.speaker_order or ()),
        *(chk.character_id for chk in (raw_output.character_checks or ())),
    ):
        if cand and cand in bundled_ids and cand not in raw_selected_bundled:
            raw_selected_bundled.append(cand)
    analysis.phase1_selected_bundled_ids = raw_selected_bundled
    has_library_in_room = any(c.character_scope != "world_bundled" for c in room_chars)
    effective_fallback_order = (
        [cid for cid in fallback_order if cid not in bundled_ids or cid in raw_selected_bundled]
        if has_library_in_room
        else fallback_order
    )

    _normalize_phase1_speakers(
        analysis,
        is_solo=is_solo,
        character=character,
        room_chars=room_chars,
        room_char_ids=room_char_ids,
        fallback_order=effective_fallback_order,
        party_action=party_action,
        message_is_synthetic=message_is_synthetic,
        character_choices=character_choices,
        remote_chars=remote_chars,
    )
    if not analysis.memory_search_queries:
        analysis.memory_search_queries = [user_message]
    _resolve_phase1_dice_and_choices(
        analysis,
        user_message=user_message,
        character=character,
        active_location=active_location,
        room_chars=room_chars,
        is_solo=is_solo,
        dice_mode=dice_mode,
        original_dice_mode=original_dice_mode,
        dice_mode_promoted=dice_mode_promoted,
        manual_dice_override=manual_dice_override,
        is_search_action=is_search_action,
        search_focus=search_focus,
        persona_snapshot=persona_snapshot,
        rng=rng,
        character_choices=character_choices, party_action=party_action,
        remote_chars=remote_chars, subject_character=subject_character,
    )
    analysis.remote_comms_character_ids = [c.id for c in remote_chars if c.id not in room_char_ids]
    analysis.remote_comms_overflow_names = list(remote_overflow_names)
    return analysis


async def run_phase1_pre_analysis(
    *,
    user_message: str,
    character: CharacterRecord | None,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    known_entities: list[str],
    dice_mode: DiceMode = "auto",
    manual_dice_override: int | None = None,
    present_characters: list[CharacterRecord] | None = None,
    previous_speaker_id: str | None = None,
    character_states: dict[str, CharacterStateSnapshot] | None = None,
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
    rng: random.Random | None = None,
    character_choices: Mapping[str, CharacterChoiceSet] | None = None,
    message_is_synthetic: bool = False,
    persona_snapshot: PersonaRecord | None = None,
    current_player_items: Sequence[PersonaItemInstance | ItemInstance] | None = None,
    disclosure_detection_mode: DisclosureDetectionMode = "llm_intent",
    already_unlocked_keys: set[str] | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    party_action: PartyActionSpec | None = None,
    is_search_action: bool = False,
    search_focus: str | None = None,
    other_known_locations: list[CandidateKnownLocation] | None = None,
    recent_turns_excerpt: str = "",
    scene_flags: Sequence[str] = (),
    routing_rules: Sequence[ModelRoutingRule] = (),
    remote_characters: Sequence[CharacterRecord] = (),
    remote_overflow_names: Sequence[str] = (),
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
    waiting_visitors: Sequence[tuple[str, str, list[str]]] = (),
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
    primary_target_id: str | None = None,
) -> PreTurnAnalysis:
    """Execute Phase 1 Pre-Turn Analysis via the Auxiliary Clerk (with offline fallback) and resolve RNG."""
    original_dice_mode = dice_mode
    has_any_gates = any(cs.has_gates for cs in (character_choices or {}).values())
    dice_mode_promoted = False
    if dice_mode == "disabled" and (has_any_gates or is_search_action):
        dice_mode = "forced" if is_search_action else "auto"
        dice_mode_promoted = True

    room_chars = (
        list(present_characters)
        if present_characters is not None
        else ([character] if character is not None else [])
    )
    remote_chars = list(remote_characters)
    is_solo = len(room_chars) == 0
    room_char_ids = {c.id for c in room_chars}
    decomp = (
        decomposed_message
        if decomposed_message is not None
        else decompose_user_message(user_message, room_chars)
    )
    fallback_order = select_speaker_order(
        user_message,
        room_chars,
        previous_speaker_id=previous_speaker_id,
        decomposed_message=decomp,
    )
    scorable_routing_rules = get_llm_scorable_rules(routing_rules)
    system_prompt = render_template(prompt_template or get_default_prompt("clerk_pre_turn_system"))
    user_prompt = _build_phase1_hints_and_user_prompt(
        user_message=user_message,
        character=character,
        active_location=active_location,
        neighbors=neighbors,
        known_entities=known_entities,
        dice_mode=dice_mode,
        is_solo=is_solo,
        room_chars=room_chars,
        previous_speaker_id=previous_speaker_id,
        character_states=character_states,
        persona_snapshot=persona_snapshot,
        current_player_items=current_player_items,
        decomp=decomp,
        party_action=party_action,
        other_known_locations=other_known_locations,
        recent_turns_excerpt=recent_turns_excerpt,
        scene_flags=scene_flags,
        scorable_routing_rules=scorable_routing_rules,
        remote_characters=remote_chars,
        remote_overflow_names=remote_overflow_names,
        edge_block_overrides=edge_block_overrides,
        player_bypass_blocked_links=player_bypass_blocked_links,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass_links,
        waiting_visitors=waiting_visitors,
        subject_character=subject_character,
        subject_state=subject_state,
        primary_target_id=primary_target_id,
    )

    raw_output, analysis = await _invoke_phase1_llm_or_heuristic(
        system_prompt=system_prompt, user_prompt=user_prompt,
        schema_cls=PreTurnWithRoutingLLMOutput if scorable_routing_rules else PreTurnLLMOutput,
        clerk_prof=profile or settings.clerk_profile, user_message=user_message,
        active_location=active_location, neighbors=neighbors, known_entities=known_entities,
        room_chars=room_chars, previous_speaker_id=previous_speaker_id,
        persona_snapshot=persona_snapshot, current_player_items=current_player_items,
        already_unlocked_keys=already_unlocked_keys, decomp=decomp, party_action=party_action,
        other_known_locations=other_known_locations, remote_characters=remote_chars,
        edge_block_overrides=edge_block_overrides, waiting_visitors=waiting_visitors,
        subject_character=subject_character, subject_state=subject_state,
    )

    _ = subject_character, subject_state
    return _finalize_phase1_pre_analysis(
        analysis, raw_output=raw_output, user_message=user_message, character=character,
        active_location=active_location, room_chars=room_chars, room_char_ids=room_char_ids,
        remote_chars=remote_chars, remote_overflow_names=remote_overflow_names,
        fallback_order=fallback_order, is_solo=is_solo, dice_mode=dice_mode,
        original_dice_mode=original_dice_mode, dice_mode_promoted=dice_mode_promoted,
        manual_dice_override=manual_dice_override, is_search_action=is_search_action,
        search_focus=search_focus, persona_snapshot=persona_snapshot,
        current_player_items=current_player_items, disclosure_detection_mode=disclosure_detection_mode,
        already_unlocked_keys=already_unlocked_keys, present_characters_count=len(present_characters) if present_characters is not None else len(room_chars),
        rng=rng, character_choices=character_choices, party_action=party_action,
        message_is_synthetic=message_is_synthetic, subject_character=subject_character, subject_state=subject_state,
    )
