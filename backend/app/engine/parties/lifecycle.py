"""Core party queries, co-location strictness reconciliation, and membership lifecycle mutations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import random
import re
from typing import Literal
import uuid

from app.engine.movement import (
    RoutineCueState,
    evaluate_routine_schedule_state,
    parse_routine_world_timestamp,
)
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.party import (
    EXCUSED_DEPARTURE_MIN_LATE_MINUTES,
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyInviteDecision,
    PartyInviteOutcome,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.turn import ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationEdge


def find_member_party(
    parties: Sequence[PartyRecord],
    member_id: str,
) -> PartyRecord | None:
    """Return the single active party containing member_id, or None."""
    for party in parties:
        if member_id in party.member_ids:
            return party
    return None


def get_player_party(parties: Sequence[PartyRecord]) -> PartyRecord | None:
    """Return the party containing the player sentinel ('user'), if any."""
    return find_member_party(parties, USER_PARTY_MEMBER_ID)


def get_npc_only_parties(parties: Sequence[PartyRecord]) -> list[PartyRecord]:
    """Return all active parties that do not contain 'user'."""
    return [p for p in parties if USER_PARTY_MEMBER_ID not in p.member_ids]


def get_co_located_player_party_npcs(
    parties: Sequence[PartyRecord],
    active_location_id: str,
) -> list[str]:
    """Return NPC member IDs in the player's party co-located at active_location_id."""
    party = get_player_party(parties)
    if party is None or party.location_id != active_location_id:
        return []
    return [mid for mid in party.member_ids if mid != USER_PARTY_MEMBER_ID]


def default_party_name(
    member_ids: Sequence[str],
    name_map: Mapping[str, str] | None = None,
) -> str:
    """Generate a concise fallback display name for a party."""
    if USER_PARTY_MEMBER_ID in member_ids:
        return "Your Party"
    labels = [
        (name_map or {}).get(mid, mid)
        for mid in member_ids
        if mid != USER_PARTY_MEMBER_ID
    ]
    if not labels:
        return "Companion Group"
    if len(labels) == 2:
        return f"{labels[0]} & {labels[1]}"
    return f"{labels[0]}, {labels[1]} +{len(labels) - 2}"


def elect_party_leader(
    member_ids: Sequence[str],
    *,
    current_leader_id: str | None = None,
    rng: random.Random | None = None,
) -> str:
    """Elect a leader ID: 'user' if present, preserve valid leader, or random NPC."""
    unique_ids = list(dict.fromkeys(member_ids))
    if not unique_ids:
        raise ValueError("Cannot elect a leader for an empty member list.")
    if USER_PARTY_MEMBER_ID in unique_ids:
        return USER_PARTY_MEMBER_ID
    if current_leader_id and current_leader_id in unique_ids:
        return current_leader_id
    chooser = rng or random
    return chooser.choice(unique_ids)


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
    if not raw_target or raw_target == current_location_id or raw_target == SECRET_ROUTINE_LOCATION_SENTINEL:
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
) -> list[str] | None:
    """Return role- and eligibility-scoped travel_intent enum values for Phase 3 grammar."""
    party = find_member_party(active_parties, character_id)
    if player_moving:
        if party is not None and party.location_id == active_location_id:
            if USER_PARTY_MEMBER_ID in party.member_ids:
                return ["default", "stay_behind"]
            if party.leader_id != character_id:
                return ["default", "stay_behind", "follow_player"]
            return ["default", "follow_player"]
        return ["default", "follow_player"]

    if is_narrator:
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
        if party.location_id != active_location_id or USER_PARTY_MEMBER_ID in party.member_ids:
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


def _pause_plan_in_party(
    plan: MovementPlan | None,
    party_status: Literal["paused_in_player_party", "paused_in_npc_party"] = "paused_in_player_party",
) -> MovementPlan | None:
    """Pause an active solo MovementPlan cleanly while its owner belongs to a party."""
    return pause_plan_in_party(plan, party_status)


def _pause_plan_in_player_party(plan: MovementPlan | None) -> MovementPlan | None:
    """Compatibility wrapper pausing a solo MovementPlan while its owner travels in Your Party."""
    return pause_plan_in_party(plan, "paused_in_player_party")


def reconcile_parties_strict_colocation(
    parties: Sequence[PartyRecord],
    member_locations: Mapping[str, str],
    *,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    split_plan_transfers_out: dict[str, MovementPlan] | None = None,
) -> list[PartyRecord]:
    """Enforce Model 1 strict co-location and single-party disjointness."""
    claimed_members: set[str] = set()
    used_party_ids: set[str] = set()
    reconciled: list[PartyRecord] = []

    for party in parties:
        eligible_members: list[str] = []
        for mid in party.member_ids:
            if mid not in claimed_members and mid in member_locations:
                eligible_members.append(mid)
                claimed_members.add(mid)
        if len(eligible_members) < 2:
            if (
                split_plan_transfers_out is not None
                and USER_PARTY_MEMBER_ID not in party.member_ids
                and party.movement_plan is not None
                and len(eligible_members) == 1
                and eligible_members[0] != USER_PARTY_MEMBER_ID
            ):
                split_plan_transfers_out[eligible_members[0]] = party.movement_plan
            continue

        clusters_by_loc: dict[str, list[str]] = {}
        for mid in eligible_members:
            loc_id = member_locations[mid]
            clusters_by_loc.setdefault(loc_id, []).append(mid)

        ordered_clusters = sorted(
            clusters_by_loc.items(),
            key=lambda kv: (
                0 if USER_PARTY_MEMBER_ID in kv[1] else 1,
                0 if kv[0] == party.location_id else 1,
                0 if party.leader_id in kv[1] else 1,
            ),
        )
        kept_plan_in_cluster = False
        solo_candidates: list[tuple[str, str]] = []
        for loc_id, cluster_members in ordered_clusters:
            if len(cluster_members) < 2:
                for solo_cid in cluster_members:
                    if solo_cid != USER_PARTY_MEMBER_ID:
                        solo_candidates.append((loc_id, solo_cid))
                continue
            has_user = USER_PARTY_MEMBER_ID in cluster_members
            prev_had_user = USER_PARTY_MEMBER_ID in party.member_ids
            pid = party.id if party.id not in used_party_ids else f"party_{uuid.uuid4().hex[:8]}"
            used_party_ids.add(pid)

            leader = elect_party_leader(
                cluster_members,
                current_leader_id=(
                    USER_PARTY_MEMBER_ID
                    if has_user
                    else (party.leader_id if party.leader_id in cluster_members else None)
                ),
                rng=rng,
            )
            eff_name = party.name
            if not eff_name or (not has_user and prev_had_user and eff_name == "Your Party"):
                eff_name = default_party_name(cluster_members, name_map)

            inherited_plan = (
                party.movement_plan if (not has_user and not kept_plan_in_cluster) else None
            )
            if inherited_plan is not None:
                kept_plan_in_cluster = True

            reconciled.append(
                PartyRecord(
                    id=pid,
                    name=eff_name,
                    member_ids=cluster_members,
                    leader_id=leader,
                    location_id=loc_id,
                    shared_goal=party.shared_goal,
                    formed_at_turn_id=party.formed_at_turn_id or turn_id,
                    movement_plan=inherited_plan,
                )
            )
        if (
            split_plan_transfers_out is not None
            and not kept_plan_in_cluster
            and USER_PARTY_MEMBER_ID not in party.member_ids
            and party.movement_plan is not None
            and solo_candidates
        ):
            solo_candidates.sort(
                key=lambda item: (
                    0 if item[0] == party.location_id else 1,
                    0 if item[1] == party.leader_id else 1,
                )
            )
            _solo_loc, winner_cid = solo_candidates[0]
            split_plan_transfers_out[winner_cid] = party.movement_plan
    return reconciled


def apply_party_leave(
    parties: Sequence[PartyRecord],
    *,
    active_location_id: str,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
) -> tuple[list[PartyRecord], PartyEventDelta]:
    """Remove 'user' from their active party; preserve >=2 co-located NPCs as an NPC party."""
    delta = PartyEventDelta(action_kind="leave")
    updated: list[PartyRecord] = []

    for p in parties:
        if USER_PARTY_MEMBER_ID not in p.member_ids:
            updated.append(p)
            continue
        remaining = [m for m in p.member_ids if m != USER_PARTY_MEMBER_ID]
        delta.departed_member_ids.append(USER_PARTY_MEMBER_ID)
        if len(remaining) >= 2:
            new_leader = elect_party_leader(remaining, rng=rng)
            new_name = (
                default_party_name(remaining, name_map)
                if not p.name or p.name == "Your Party"
                else p.name
            )
            updated.append(
                PartyRecord(
                    id=p.id,
                    name=new_name,
                    member_ids=remaining,
                    leader_id=new_leader,
                    location_id=p.location_id or active_location_id,
                    shared_goal=p.shared_goal,
                    formed_at_turn_id=p.formed_at_turn_id or turn_id,
                    movement_plan=p.movement_plan,
                )
            )
            delta.updated_party_ids.append(p.id)
            leader_label = (name_map or {}).get(new_leader, new_leader)
            delta.notes.append(
                f"You left the party; remaining companions stay together as '{new_name}' (leader: {leader_label})."
            )
        else:
            delta.disbanded_party_ids.append(p.id)
            delta.notes.append("You left the party; the party dissolved.")

    return updated, delta


def apply_party_kick(
    parties: Sequence[PartyRecord],
    target_ids: Sequence[str],
    *,
    name_map: Mapping[str, str] | None = None,
) -> tuple[list[PartyRecord], PartyEventDelta]:
    """Remove target NPC IDs from the player's party cleanly."""
    target_set = set(target_ids)
    delta = PartyEventDelta(action_kind="kick")
    updated: list[PartyRecord] = []

    for p in parties:
        if USER_PARTY_MEMBER_ID not in p.member_ids:
            updated.append(p)
            continue
        kicked_here = [m for m in p.member_ids if m != USER_PARTY_MEMBER_ID and m in target_set]
        remaining = [m for m in p.member_ids if m not in target_set]
        delta.departed_member_ids.extend(kicked_here)
        kicked_names = ", ".join((name_map or {}).get(cid, cid) for cid in kicked_here)
        if len(remaining) >= 2:
            updated.append(
                p.model_copy(
                    update={
                        "member_ids": remaining,
                        "leader_id": USER_PARTY_MEMBER_ID,
                    }
                )
            )
            delta.updated_party_ids.append(p.id)
            if kicked_names:
                delta.notes.append(f"Removed from your party: {kicked_names}.")
        else:
            delta.disbanded_party_ids.append(p.id)
            delta.notes.append(f"Removed {kicked_names or 'companion'}; the party dissolved.")

    return updated, delta


def apply_party_disband(
    parties: Sequence[PartyRecord],
    party_id: str,
) -> tuple[list[PartyRecord], PartyEventDelta]:
    """Dissolve the specified party completely."""
    delta = PartyEventDelta(action_kind="disband")
    updated: list[PartyRecord] = []
    for p in parties:
        if p.id == party_id:
            delta.disbanded_party_ids.append(p.id)
            delta.departed_member_ids.extend(p.member_ids)
            delta.notes.append(f"Disbanded party '{p.name or p.id}'.")
        else:
            updated.append(p)
    return updated, delta


def apply_party_invite_acceptances(
    parties: Sequence[PartyRecord],
    *,
    accepted_ids: Sequence[str],
    outcomes: Sequence[PartyInviteOutcome],
    active_location_id: str,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    split_plan_transfers_out: dict[str, MovementPlan] | None = None,
) -> tuple[list[PartyRecord], PartyEventDelta]:
    """Commit accepted invitees into 'user' party, cleanly splitting from any prior NPC party."""
    accepted_ordered = list(dict.fromkeys(cid for cid in accepted_ids if cid != USER_PARTY_MEMBER_ID))
    accepted_set = set(accepted_ordered)
    delta = PartyEventDelta(action_kind="invite")

    player_party = get_player_party(parties)
    working: list[PartyRecord] = []

    for p in parties:
        if player_party and p.id == player_party.id:
            continue
        removed = [m for m in p.member_ids if m in accepted_set]
        if not removed:
            working.append(p)
            continue
        remaining = [m for m in p.member_ids if m not in accepted_set]
        delta.departed_member_ids.extend(removed)
        if len(remaining) >= 2:
            new_leader = elect_party_leader(
                remaining,
                current_leader_id=p.leader_id if p.leader_id in remaining else None,
                rng=rng,
            )
            working.append(
                p.model_copy(
                    update={
                        "member_ids": remaining,
                        "leader_id": new_leader,
                    }
                )
            )
            delta.updated_party_ids.append(p.id)
        else:
            if (
                split_plan_transfers_out is not None
                and len(remaining) == 1
                and p.movement_plan is not None
            ):
                split_plan_transfers_out[remaining[0]] = p.movement_plan
            delta.disbanded_party_ids.append(p.id)

    joined_party_id: str | None = player_party.id if player_party else None
    if accepted_ordered:
        if player_party is not None:
            new_members = list(dict.fromkeys([*player_party.member_ids, *accepted_ordered]))
            updated_player_party = player_party.model_copy(
                update={
                    "member_ids": new_members,
                    "leader_id": USER_PARTY_MEMBER_ID,
                    "location_id": active_location_id,
                }
            )
            working.insert(0, updated_player_party)
            if updated_player_party.id not in delta.updated_party_ids:
                delta.updated_party_ids.append(updated_player_party.id)
        else:
            pid = f"party_{uuid.uuid4().hex[:8]}"
            joined_party_id = pid
            new_party = PartyRecord(
                id=pid,
                name="Your Party",
                member_ids=[USER_PARTY_MEMBER_ID, *accepted_ordered],
                leader_id=USER_PARTY_MEMBER_ID,
                location_id=active_location_id,
                formed_at_turn_id=turn_id,
            )
            working.insert(0, new_party)
            delta.formed_party_ids.append(pid)
    elif player_party is not None:
        working.insert(0, player_party)

    resolved_outcomes = [
        o.model_copy(
            update={"joined_party_id": joined_party_id if o.decision == "accept" else None}
        )
        for o in outcomes
    ]
    delta.invite_outcomes = resolved_outcomes
    for o in resolved_outcomes:
        verb = "joined your party" if o.decision == "accept" else "declined the party invitation"
        delta.notes.append(f"{o.character_name} {verb}.")

    return working, delta


def create_npc_only_party(
    parties: Sequence[PartyRecord],
    *,
    member_ids: Sequence[str],
    member_locations: Mapping[str, str],
    name: str | None = None,
    shared_goal: str | None = None,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    movement_plan: MovementPlan | None = None,
    preferred_leader_ids: Sequence[str] | set[str] = (),
) -> tuple[list[PartyRecord], PartyRecord]:
    """Create a co-located NPC-only party with leader election, enforcing disjointness."""
    clean_ids = list(dict.fromkeys(str(m).strip() for m in member_ids if str(m).strip()))
    if USER_PARTY_MEMBER_ID in clean_ids:
        raise ValueError("Cannot create an NPC-only party containing 'user'.")
    if len(clean_ids) < 2:
        raise ValueError("An NPC party requires at least 2 distinct characters.")

    for cid in clean_ids:
        if cid not in member_locations:
            raise ValueError(f"Character '{cid}' is not active in this campaign.")
        existing = find_member_party(parties, cid)
        if existing is not None:
            c_label = (name_map or {}).get(cid, cid)
            raise ValueError(
                f"{c_label} already belongs to party '{existing.name or existing.id}'."
            )

    locs = {member_locations[cid] for cid in clean_ids}
    if len(locs) != 1:
        raise ValueError("All members of an NPC party must share the same current location.")
    loc_id = next(iter(locs))

    preferred_set = set(preferred_leader_ids)
    leader_pool = [cid for cid in clean_ids if cid in preferred_set] or clean_ids
    leader_id = elect_party_leader(leader_pool, rng=rng)
    pid = f"party_{uuid.uuid4().hex[:8]}"
    eff_name = (name or "").strip() or default_party_name(clean_ids, name_map)
    created = PartyRecord(
        id=pid,
        name=eff_name,
        member_ids=clean_ids,
        leader_id=leader_id,
        location_id=loc_id,
        shared_goal=(shared_goal or "").strip() or None,
        formed_at_turn_id=turn_id,
        movement_plan=movement_plan,
    )
    return [*parties, created], created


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


def apply_phase5_party_action(
    working_parties: list[PartyRecord],
    *,
    party_action: PartyActionSpec | None,
    all_character_locations: Mapping[str, str],
    start_location_id: str,
    in_transit_ids: set[str],
    cognitions: Mapping[str, CognitionBlock],
    names: Mapping[str, str],
    turn_id: str,
    rng: random.Random | None,
    split_transfers: dict[str, MovementPlan],
) -> tuple[list[PartyRecord], PartyEventDelta | None]:
    """Execute Phase 5 invite/leave/kick/disband party action on working parties."""
    if party_action is None:
        return working_parties, None
    if party_action.kind == "invite":
        current_player_party = get_player_party(working_parties)
        already_in_party = set(current_player_party.member_ids) if current_player_party else set()
        target_ids = list(party_action.target_character_ids) or [
            cid
            for cid, loc_id in all_character_locations.items()
            if loc_id == start_location_id
            and cid not in already_in_party
            and cid not in in_transit_ids
        ]
        outcomes: list[PartyInviteOutcome] = []
        accepted_ids: list[str] = []
        for tid in target_ids:
            if tid in already_in_party or tid in in_transit_ids:
                continue
            cog = cognitions.get(tid)
            decision: PartyInviteDecision = (
                "accept"
                if cog is not None and not cog.skipped and cog.party_invite_decision == "accept"
                else "refuse"
            )
            reason = (cog.want or cog.feeling or "").strip()[:160] if cog else ""
            outcomes.append(
                PartyInviteOutcome(
                    character_id=tid,
                    character_name=names.get(tid, tid),
                    decision=decision,
                    reason=reason,
                )
            )
            if decision == "accept":
                accepted_ids.append(tid)
        return apply_party_invite_acceptances(
            working_parties,
            accepted_ids=accepted_ids,
            outcomes=outcomes,
            active_location_id=start_location_id,
            turn_id=turn_id,
            name_map=names,
            rng=rng,
            split_plan_transfers_out=split_transfers,
        )
    if party_action.kind == "leave":
        return apply_party_leave(
            working_parties,
            active_location_id=start_location_id,
            turn_id=turn_id,
            name_map=names,
            rng=rng,
        )
    if party_action.kind == "kick":
        return apply_party_kick(
            working_parties, party_action.target_character_ids, name_map=names
        )
    player_party = get_player_party(working_parties)
    if player_party is not None:
        return apply_party_disband(working_parties, player_party.id)
    return working_parties, PartyEventDelta(action_kind="disband")
