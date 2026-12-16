"""Travel intent enums, excused departure eligibility, and escort/mention text signals."""

from __future__ import annotations

from collections.abc import Sequence
import re

from app.engine.movement import (
    RoutineCueState,
    evaluate_routine_schedule_state,
    has_live_ongoing_appointment,
    parse_routine_world_timestamp,
)
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    EXCUSED_DEPARTURE_MIN_LATE_MINUTES,
    MovementPlan,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    is_plan_paused_in_party,
)
from app.schemas.turn import ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationEdge

_ESCORT_CUE_RE = re.compile(
    r"\b(?:(?:lead(?:s|ing)?|led|guid(?:e[sd]?|ing)|escort(?:s|ed|ing)?|accompan(?:y|ies|ied|ying))"
    r"\s+(?:the\s+way|you|me|us|ahead|along|through|into|toward(?:s)?|down|up|out|inside|outside|back)"
    r"|follow(?:s|ed|ing)?\s+(?:you|me|us|along|behind|after|closely|into|through|toward(?:s)?|out|inside))\b",
    re.IGNORECASE,
)
_ESCORT_NAMED_MOVE_RE = re.compile(
    r"\b(?:lead(?:s|ing)?|led|guid(?:e[sd]?|ing)|escort(?:s|ed|ing)?|accompan(?:y|ies|ied|ying))"
    r"\s+[A-Z][a-z]{1,24}\s+(?:through|into|toward(?:s)?|down|up|out|across|past|to|along|inside|outside)\b"
)
_TOGETHER_MOVE_VERB_RE = re.compile(
    r"\b(?:walk(?:s|ed|ing)?|head(?:s|ed|ing)?|step(?:s|ped|ping)?|"
    r"duck(?:s|ed|ing)?|slip(?:s|ped|ping)?|move(?:s|d|ing)?|go(?:es|ing)?|went)\b",
    re.IGNORECASE,
)
_PLAYER_COMPANION_RE = re.compile(
    r"\b(?:with|beside|alongside|ahead\s+of|behind)\s+(?:you|me|us)\b|\btogether\b",
    re.IGNORECASE,
)
_STAY_RE = re.compile(
    r"\b(?:stay(?:s|ed|ing)?\s+(?:here|behind|put)|remain(?:s|ed|ing)?\s+(?:here|behind)|"
    r"wait(?:s|ed|ing)?\s+(?:here|behind)|refuses?\s+to\s+(?:follow|come|go)|"
    r"(?:won't|will\s+not|doesn't|does\s+not)\s+(?:follow|come|go))\b",
    re.IGNORECASE,
)
_USER_ASK_LEAD_RE = re.compile(
    r"\b(?:lead\s+the\s+way|show\s+me\s+(?:to|the\s+way)|take\s+me\s+(?:to|there)|guide\s+me)\b",
    re.IGNORECASE,
)


def _find_member_party(parties: Sequence[PartyRecord], member_id: str) -> PartyRecord | None:
    for party in parties:
        if member_id in party.member_ids:
            return party
    return None


def is_unit_eligible_for_excused_departure(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge] = (),
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
) -> tuple[bool, RoutineCueState | None]:
    """Return (eligible, live_cue) when a non-player-party Mode 2 unit is >= 15m overdue and can depart."""
    if (
        plan is None
        or bool(plan.route_stops)
        or plan.mode != "routine"
        or plan.in_transit
        or is_plan_paused_in_party(plan)
        or has_live_ongoing_appointment(plan)
        or (not plan.routine_entries and not plan.appointments)
        or not world_timestamp
        or parse_routine_world_timestamp(world_timestamp) is None
    ):
        return False, None

    cue = evaluate_routine_schedule_state(
        plan,
        current_location_id=current_location_id,
        world_timestamp=world_timestamp,
        edges=world_edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_ids=non_secret_reachable_location_ids,
    )
    if (
        cue.cue_kind != "overdue"
        or cue.late_by_minutes < EXCUSED_DEPARTURE_MIN_LATE_MINUTES
        or cue.blocked_reason
    ):
        return False, cue
    if cue.is_appointment:
        matched_appt = next((a for a in plan.appointments if a.id == cue.appointment_id), None)
        raw_target = matched_appt.location_id if matched_appt is not None else ""
    else:
        if cue.target_index < 0 or cue.target_index >= len(plan.routine_entries):
            return False, cue
        raw_target = plan.routine_entries[cue.target_index].location_id
    if not raw_target or raw_target in (current_location_id, SECRET_ROUTINE_LOCATION_SENTINEL):
        return False, cue
    return True, cue


def _is_character_excuse_suppressed_by_turn(
    character_id: str,
    *,
    pre_turn: PreTurnAnalysis | None,
    choice_resolution: ChoiceResolution | None,
    physical_stance: str | None,
) -> bool:
    if physical_stance in ("restrained", "incapacitated"):
        return True
    if choice_resolution is not None:
        return True
    if pre_turn is not None and pre_turn.party_action is not None:
        pa = pre_turn.party_action
        if pa.kind == "invite" and (
            not pa.target_character_ids or character_id in pa.target_character_ids
        ):
            return True
    return False


def resolve_character_travel_intent_enum(
    character_id: str,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    *,
    player_moving: bool = True,
    is_narrator: bool = False,
    pre_turn: PreTurnAnalysis | None = None,
    choice_resolution: ChoiceResolution | None = None,
    character_state: CharacterStateSnapshot | None = None,
    world_timestamp: str | None = None,
    world_edges: Sequence[LocationEdge] = (),
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    leader_excusing_self: bool = False,
    leader_excuse_eligible: bool = False,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[str] | None:
    """Return role- and eligibility-scoped travel_intent enum values for Phase 3 grammar."""
    party = _find_member_party(active_parties, character_id)
    party_is_player = (
        party is not None
        and party_contains_controlled_actor(
            party.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
    )
    if player_moving:
        if party is not None and party.location_id == active_location_id:
            if party_is_player:
                return ["default", "stay_behind"]
            if party.leader_id != character_id:
                return ["default", "stay_behind", "follow_player"]
            return ["default", "follow_player"]
        return ["default", "follow_player"]

    if is_narrator:
        return None
    if getattr(character_state, "autonomy_stance", "autonomous") == "cautious":
        return None
    stance = character_state.physical_stance if character_state is not None else "unspecified"
    if _is_character_excuse_suppressed_by_turn(
        character_id,
        pre_turn=pre_turn,
        choice_resolution=choice_resolution,
        physical_stance=stance,
    ):
        return None

    if party is not None:
        if party.location_id != active_location_id or party_is_player:
            return None
        if party.leader_id == character_id:
            eligible, _ = is_unit_eligible_for_excused_departure(
                party.movement_plan,
                current_location_id=party.location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                valid_location_ids=valid_location_ids,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            )
            return ["default", "excuse_self"] if eligible else None
        if leader_excusing_self or leader_excuse_eligible:
            return ["default", "stay_behind"]
        return None

    if character_state is None or character_state.current_location_id != active_location_id:
        return None
    eligible, _ = is_unit_eligible_for_excused_departure(
        character_state.movement_plan,
        current_location_id=character_state.current_location_id,
        world_timestamp=world_timestamp,
        world_edges=world_edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
    )
    return ["default", "excuse_self"] if eligible else None


def is_character_mentioned_word_bounded(character_name: str, text: str) -> bool:
    """Return True when full name (whole-word) or >=3-char first name appears in text."""
    clean = " ".join((character_name or "").strip().split()).lower()
    if not clean or not text:
        return False
    text_low = text.lower()
    if re.search(rf"\b{re.escape(clean)}\b", text_low):
        return True
    first_tok = clean.split()[0]
    return len(first_tok) >= 3 and bool(re.search(rf"\b{re.escape(first_tok)}\b", text_low))


def _segment_has_escort_signal(seg: str) -> bool:
    return bool(
        _ESCORT_CUE_RE.search(seg)
        or _ESCORT_NAMED_MOVE_RE.search(seg)
        or (_TOGETHER_MOVE_VERB_RE.search(seg) and _PLAYER_COMPANION_RE.search(seg))
    )


def is_character_escorting_in_text(
    character_name: str,
    user_message: str,
    raw_prose: str,
) -> bool:
    """Return True when text depicts character leading, escorting, or moving with the player."""
    u_msg = user_message or ""
    p_text = raw_prose or ""
    combined = f"{u_msg}\n{p_text}"
    if not is_character_mentioned_word_bounded(character_name, combined):
        return False
    clean = " ".join((character_name or "").strip().split()).lower()
    first_tok = clean.split()[0]
    pats = [re.escape(clean)] + ([re.escape(first_tok)] if len(first_tok) >= 3 and first_tok != clean else [])
    name_alt = "|".join(pats)

    prose_stay = False
    prose_escort = False
    for seg in re.split(r"(?<=[.!?])\s+|\n+", p_text):
        s_clean = seg.strip()
        if not s_clean or not is_character_mentioned_word_bounded(character_name, s_clean):
            continue
        if _STAY_RE.search(s_clean):
            prose_stay = True
            continue
        if _segment_has_escort_signal(s_clean):
            prose_escort = True
    if prose_escort:
        return True
    if prose_stay:
        return False

    follow_npc_re = re.compile(
        rf"\b(?:follow(?:s|ed|ing)?|trail(?:s|ed|ing)?|walk(?:s|ed|ing)?\s+(?:behind|after|with)|"
        rf"step(?:s|ped|ping)?\s+(?:behind|after)|fall(?:s|ing)?\s+in\s+behind)\s+(?:{name_alt})\b",
        re.IGNORECASE,
    )
    if follow_npc_re.search(combined):
        return True
    if is_character_mentioned_word_bounded(character_name, u_msg) and _USER_ASK_LEAD_RE.search(u_msg):
        return True

    for seg in re.split(r"(?<=[.!?])\s+|\n+", u_msg):
        s_clean = seg.strip()
        if not s_clean or not is_character_mentioned_word_bounded(character_name, s_clean):
            continue
        if not _STAY_RE.search(s_clean) and _segment_has_escort_signal(s_clean):
            return True
    return False
