"""Pure deterministic engine helpers for parties, /party slash parsing, co-location, and prompt directives."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import html
import random
import re
from typing import Literal
import uuid

from app.engine.movement import (
    RoutineCueState,
    evaluate_routine_schedule_state,
    execute_excused_departure_step,
    get_in_transit_character_ids,
    parse_routine_world_timestamp,
    reroute_movement_plan_after_relocation,
)
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.party import (
    EXCUSED_DEPARTURE_MIN_LATE_MINUTES,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    LocationOverrideMoveMode,
    MovementEvent,
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyInviteDecision,
    PartyInviteOutcome,
    PartyRecord,
)
from app.schemas.turn import CanonicalOutcomeTier, ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationEdge

# ---------------------------------------------------------------------------
# Basic Queries & Formatting
# ---------------------------------------------------------------------------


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
        or plan.mode != "routine"
        or plan.in_transit
        or plan.status == "paused_in_player_party"
        or not plan.routine_entries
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


# ---------------------------------------------------------------------------
# Strict Co-Location & Single-Party Disjointness Reconciliation (Model 1)
# ---------------------------------------------------------------------------


def _pause_plan_in_player_party(plan: MovementPlan | None) -> MovementPlan | None:
    """Pause an active solo MovementPlan cleanly while its owner travels in Your Party."""
    if plan is None:
        return None
    if plan.mode != "routine" and plan.status == "arrived" and not plan.loop:
        return plan
    return plan.model_copy(
        update={
            "status": "paused_in_player_party",
            "in_transit": False,
            "leg_elapsed_minutes": 0.0,
            "dwell_remaining_minutes": 0.0,
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
        }
    )


def reconcile_parties_strict_colocation(
    parties: Sequence[PartyRecord],
    member_locations: Mapping[str, str],
    *,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    split_plan_transfers_out: dict[str, MovementPlan] | None = None,
) -> list[PartyRecord]:
    """Enforce Model 1 strict co-location and single-party disjointness.

    - Any member may appear in at most one party (first occurrence wins).
    - Members within a party are clustered by current location.
    - Every cluster of size >= 2 survives as a co-located party (keeping 'user' as
      leader if present, or keeping/randomly electing an NPC leader if 'user' departed).
    - Clusters of size < 2 dissolve cleanly, transferring an NPC party's movement plan
      when shrinking from >=2 down to a single solo NPC.
    """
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

        # Process player cluster first, then original-location cluster, then leader cluster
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
            if party.id not in used_party_ids:
                pid = party.id
            else:
                pid = f"party_{uuid.uuid4().hex[:8]}"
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


# ---------------------------------------------------------------------------
# Party Lifecycle Mutations (Leave / Kick / Disband / Invite / NPC CRUD)
# ---------------------------------------------------------------------------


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
            delta.notes.append(
                f"Removed {kicked_names or 'companion'}; the party dissolved."
            )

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

    # 1. Remove accepted NPCs from any existing NPC-only party (preserving >=2 or dissolving <2)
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

    # 2. Add accepted NPCs to player party (or form a new one)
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
            update={
                "joined_party_id": joined_party_id if o.decision == "accept" else None
            }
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


# ---------------------------------------------------------------------------
# Phase 5 Deterministic Spatial & Party Reconciliation
# ---------------------------------------------------------------------------


def _delta_location_transition(delta: object | None) -> tuple[str, str | None]:
    if delta is None:
        return "stay_here", None
    return (
        getattr(delta, "location_transition", "stay_here"),
        getattr(delta, "target_location_id", None),
    )


def resolve_phase5_spatial_and_parties(
    *,
    prior_parties: Sequence[PartyRecord],
    start_location_id: str,
    new_player_location_id: str,
    all_character_locations: Mapping[str, str],
    cognitions: Mapping[str, CognitionBlock],
    char_deltas: Mapping[str, object],
    valid_neighbor_ids: set[str],
    is_narrator_turn: bool,
    party_action: PartyActionSpec | None,
    turn_id: str,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None = None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    world_timestamp: str | None = None,
    prev_world_timestamp: str | None = None,
    turn_elapsed_minutes: float = 0.0,
    prev_physical_stances: Mapping[str, str] | None = None,
    location_names: Mapping[str, str] | None = None,
    excused_departed_party_ids_out: set[str] | None = None,
    excused_departed_char_ids_out: set[str] | None = None,
    excused_in_transit_char_ids_out: set[str] | None = None,
    choice_target_ids: set[str] | None = None,
) -> tuple[list[PartyRecord], dict[str, str], PartyEventDelta | None]:
    """Resolve authoritative Phase 5 member locations and Model 1 party state."""
    names = name_map or {}
    loc_names = location_names or {}
    player_moved = new_player_location_id != start_location_id
    end_locs: dict[str, str] = {
        cid: loc_id for cid, loc_id in all_character_locations.items()
    }
    in_transit_ids = get_in_transit_character_ids(prior_parties)
    for cid, c_plan in (prior_char_movement_plans or {}).items():
        if c_plan is not None and c_plan.in_transit:
            in_transit_ids.add(cid)

    # Case A: Narrator turns strictly obey co-located player party rules (never drag non-party NPCs)
    if is_narrator_turn:
        split_transfers: dict[str, MovementPlan] = {}
        if player_moved:
            player_party = get_player_party(prior_parties)
            co_located_party_npcs = (
                set(player_party.member_ids) - {USER_PARTY_MEMBER_ID}
                if player_party is not None and player_party.location_id == start_location_id
                else set()
            )
            for cid in co_located_party_npcs:
                if all_character_locations.get(cid, start_location_id) == start_location_id:
                    end_locs[cid] = new_player_location_id
        member_locs = {**end_locs, USER_PARTY_MEMBER_ID: new_player_location_id}
        reconciled = reconcile_parties_strict_colocation(
            prior_parties,
            member_locs,
            turn_id=turn_id,
            name_map=names,
            rng=rng,
            split_plan_transfers_out=split_transfers,
        )
        if updated_char_plans_out is not None and split_transfers:
            eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values())
            for cid, t_plan in split_transfers.items():
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    t_plan,
                    end_locs.get(cid, start_location_id),
                    edges or (),
                    valid_location_ids=eff_valid,
                    player_location_id=new_player_location_id,
                    force_resume=True,
                    world_timestamp=world_timestamp,
                )
        return reconciled, end_locs, None

    # Case B: Standard & /party turns
    working_parties = list(prior_parties)
    event_delta: PartyEventDelta | None = None
    split_transfers: dict[str, MovementPlan] = {}

    if party_action is not None:
        if party_action.kind == "invite":
            current_player_party = get_player_party(working_parties)
            already_in_party = (
                set(current_player_party.member_ids) if current_player_party else set()
            )
            target_ids = list(party_action.target_character_ids)
            if not target_ids:
                target_ids = [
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
            working_parties, event_delta = apply_party_invite_acceptances(
                working_parties,
                accepted_ids=accepted_ids,
                outcomes=outcomes,
                active_location_id=start_location_id,
                turn_id=turn_id,
                name_map=names,
                rng=rng,
                split_plan_transfers_out=split_transfers,
            )
        elif party_action.kind == "leave":
            working_parties, event_delta = apply_party_leave(
                working_parties,
                active_location_id=start_location_id,
                turn_id=turn_id,
                name_map=names,
                rng=rng,
            )
        elif party_action.kind == "kick":
            working_parties, event_delta = apply_party_kick(
                working_parties,
                party_action.target_character_ids,
                name_map=names,
            )
        elif party_action.kind == "disband":
            player_party = get_player_party(working_parties)
            if player_party is not None:
                working_parties, event_delta = apply_party_disband(
                    working_parties, player_party.id
                )
            else:
                event_delta = PartyEventDelta(action_kind="disband")

    stayed_behind_ids: list[str] = []
    followed_player_ids: list[str] = []

    def _intent_for(cid: str) -> str:
        cog = cognitions.get(cid)
        if cog is None or cog.skipped:
            return "default"
        return getattr(cog, "travel_intent", "default") or "default"

    # Resolve co-located characters (excluding mid-edge in-transit units)
    npc_parties_at_start = [
        p
        for p in working_parties
        if USER_PARTY_MEMBER_ID not in p.member_ids
        and p.location_id == start_location_id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    ]
    npc_leader_dest: dict[str, str] = {}
    eff_valid = valid_location_ids if valid_location_ids is not None else (set(end_locs.values()) | set(valid_neighbor_ids))
    eff_edges = edges or ()
    excuse_anchor_ts = prev_world_timestamp or world_timestamp

    def _effective_stance(cid: str) -> str:
        delta_obj = char_deltas.get(cid)
        ds = getattr(delta_obj, "physical_stance", "unspecified") if delta_obj is not None else "unspecified"
        if ds and ds != "unspecified":
            return str(ds)
        return str((prev_physical_stances or {}).get(cid, "unspecified") or "unspecified")

    _choice_targets = choice_target_ids or set()

    def _excuse_suppressed(cid: str) -> bool:
        if _effective_stance(cid) in ("restrained", "incapacitated"):
            return True
        if cid in _choice_targets:
            return True
        if party_action is not None and party_action.kind == "invite" and (
            not party_action.target_character_ids or cid in party_action.target_character_ids
        ):
            return True
        return False

    excused_departure_events: list[MovementEvent] = []
    excused_departed_party_ids: set[str] = set()
    excused_departed_char_ids: set[str] = set()
    excused_solo_updates: dict[str, MovementPlan] = {}
    excused_handled_cids: set[str] = set()
    partitioned_working_parties: list[PartyRecord] = []
    npc_parties_handled_as_excused: set[str] = set()

    for npc_party in npc_parties_at_start:
        lid = npc_party.leader_id
        l_intent = _intent_for(lid)
        if (
            not player_moved
            and l_intent == "excuse_self"
            and not _excuse_suppressed(lid)
            and npc_party.movement_plan is not None
        ):
            eligible, _ = is_unit_eligible_for_excused_departure(
                npc_party.movement_plan,
                current_location_id=start_location_id,
                world_timestamp=excuse_anchor_ts,
                world_edges=eff_edges,
                valid_location_ids=eff_valid,
            )
            if eligible:
                departing_members = [lid]
                staying_members: list[str] = []
                for mid in npc_party.member_ids:
                    if mid == lid:
                        continue
                    if (
                        mid in in_transit_ids
                        or _intent_for(mid) == "stay_behind"
                        or _excuse_suppressed(mid)
                    ):
                        staying_members.append(mid)
                    else:
                        departing_members.append(mid)
                depart_unit_kind: Literal["party", "solo"] = "party" if len(departing_members) >= 2 else "solo"
                depart_unit_id = npc_party.id if len(departing_members) >= 2 else lid
                depart_unit_name = (
                    (npc_party.name or default_party_name(departing_members, names))
                    if len(departing_members) >= 2
                    else names.get(lid, lid)
                )
                stepped_loc, stepped_plan, step_events = execute_excused_departure_step(
                    unit_kind=depart_unit_kind,
                    unit_id=depart_unit_id,
                    unit_name=depart_unit_name,
                    party_id=npc_party.id if len(departing_members) >= 2 else None,
                    character_id=None if len(departing_members) >= 2 else lid,
                    current_location_id=start_location_id,
                    plan=npc_party.movement_plan,
                    edges=eff_edges,
                    valid_location_ids=eff_valid,
                    location_names=loc_names,
                    turn_elapsed_minutes=turn_elapsed_minutes,
                    player_location_id=new_player_location_id,
                    prev_world_timestamp=excuse_anchor_ts,
                    new_world_timestamp=world_timestamp or excuse_anchor_ts,
                )
                if stepped_loc != start_location_id or stepped_plan.in_transit:
                    npc_parties_handled_as_excused.add(npc_party.id)
                    excused_handled_cids.update(npc_party.member_ids)
                    stayed_behind_ids.extend(staying_members)
                    for mid in departing_members:
                        end_locs[mid] = stepped_loc
                    for mid in staying_members:
                        end_locs[mid] = start_location_id
                    if stepped_plan.in_transit and excused_in_transit_char_ids_out is not None:
                        excused_in_transit_char_ids_out.update(departing_members)
                    excused_departure_events.extend(step_events)
                    if len(departing_members) >= 2:
                        excused_departed_party_ids.add(npc_party.id)
                        excused_departed_char_ids.update(departing_members)
                        partitioned_working_parties.append(
                            npc_party.model_copy(
                                update={
                                    "member_ids": departing_members,
                                    "name": npc_party.name or default_party_name(departing_members, names),
                                    "location_id": stepped_loc,
                                    "movement_plan": stepped_plan,
                                }
                            )
                        )
                        if len(staying_members) >= 2:
                            stay_leader = elect_party_leader(staying_members, rng=rng)
                            partitioned_working_parties.append(
                                PartyRecord(
                                    id=f"party_{uuid.uuid4().hex[:8]}",
                                    name=default_party_name(staying_members, names),
                                    member_ids=staying_members,
                                    leader_id=stay_leader,
                                    location_id=start_location_id,
                                    shared_goal=npc_party.shared_goal,
                                    formed_at_turn_id=turn_id,
                                    movement_plan=None,
                                )
                            )
                    else:
                        excused_departed_char_ids.add(lid)
                        excused_solo_updates[lid] = stepped_plan
                        if len(staying_members) >= 2:
                            stay_leader = elect_party_leader(staying_members, rng=rng)
                            partitioned_working_parties.append(
                                PartyRecord(
                                    id=npc_party.id,
                                    name=default_party_name(staying_members, names),
                                    member_ids=staying_members,
                                    leader_id=stay_leader,
                                    location_id=start_location_id,
                                    shared_goal=npc_party.shared_goal,
                                    formed_at_turn_id=npc_party.formed_at_turn_id or turn_id,
                                    movement_plan=None,
                                )
                            )
                    continue

        l_trans, l_target = _delta_location_transition(char_deltas.get(lid))
        if player_moved and l_intent == "follow_player":
            l_dest = new_player_location_id
            followed_player_ids.append(lid)
        elif (
            not player_moved
            and l_trans == "move_to_neighbor"
            and l_target in valid_neighbor_ids
        ):
            l_dest = str(l_target)
        else:
            l_dest = start_location_id
            if player_moved:
                stayed_behind_ids.append(lid)
        npc_leader_dest[npc_party.id] = l_dest
        end_locs[lid] = l_dest

    pre_partition_working_ids = {p.id for p in working_parties}
    if npc_parties_handled_as_excused:
        working_parties = [
            p for p in working_parties if p.id not in npc_parties_handled_as_excused
        ] + partitioned_working_parties

    for cid, orig_loc in all_character_locations.items():
        if orig_loc != start_location_id or cid in in_transit_ids or cid in excused_handled_cids:
            continue
        party = find_member_party(working_parties, cid)
        intent = _intent_for(cid)
        c_trans, c_target = _delta_location_transition(char_deltas.get(cid))

        if party is not None and USER_PARTY_MEMBER_ID in party.member_ids:
            if player_moved:
                if intent == "stay_behind":
                    end_locs[cid] = start_location_id
                    stayed_behind_ids.append(cid)
                else:
                    end_locs[cid] = new_player_location_id
                    followed_player_ids.append(cid)
            elif c_trans == "move_to_neighbor" and c_target in valid_neighbor_ids:
                end_locs[cid] = str(c_target)
            else:
                end_locs[cid] = start_location_id
        elif party is not None:
            # NPC-only party member
            if cid == party.leader_id:
                continue  # Already resolved above
            l_dest = npc_leader_dest.get(party.id, start_location_id)
            if player_moved and intent == "follow_player":
                end_locs[cid] = new_player_location_id
                followed_player_ids.append(cid)
            elif l_dest != start_location_id:
                if intent == "stay_behind":
                    end_locs[cid] = start_location_id
                    if player_moved:
                        stayed_behind_ids.append(cid)
                elif (
                    not player_moved
                    and c_trans == "move_to_neighbor"
                    and c_target in valid_neighbor_ids
                    and c_target != l_dest
                ):
                    end_locs[cid] = str(c_target)
                else:
                    end_locs[cid] = l_dest
            elif not player_moved and c_trans == "move_to_neighbor" and c_target in valid_neighbor_ids:
                end_locs[cid] = str(c_target)
            else:
                end_locs[cid] = start_location_id
                if player_moved:
                    stayed_behind_ids.append(cid)
        else:
            # Solo non-party character
            if player_moved:
                if intent == "follow_player":
                    end_locs[cid] = new_player_location_id
                    followed_player_ids.append(cid)
                else:
                    end_locs[cid] = start_location_id
                    stayed_behind_ids.append(cid)
            elif (
                intent == "excuse_self"
                and not _excuse_suppressed(cid)
            ):
                prior_c_plan = (prior_char_movement_plans or {}).get(cid)
                eligible, _ = is_unit_eligible_for_excused_departure(
                    prior_c_plan,
                    current_location_id=start_location_id,
                    world_timestamp=excuse_anchor_ts,
                    world_edges=eff_edges,
                    valid_location_ids=eff_valid,
                )
                if eligible and prior_c_plan is not None:
                    stepped_loc, stepped_plan, step_events = execute_excused_departure_step(
                        unit_kind="solo",
                        unit_id=cid,
                        unit_name=names.get(cid, cid),
                        party_id=None,
                        character_id=cid,
                        current_location_id=start_location_id,
                        plan=prior_c_plan,
                        edges=eff_edges,
                        valid_location_ids=eff_valid,
                        location_names=loc_names,
                        turn_elapsed_minutes=turn_elapsed_minutes,
                        player_location_id=new_player_location_id,
                        prev_world_timestamp=excuse_anchor_ts,
                        new_world_timestamp=world_timestamp or excuse_anchor_ts,
                    )
                    if stepped_loc != start_location_id or stepped_plan.in_transit:
                        end_locs[cid] = stepped_loc
                        excused_departed_char_ids.add(cid)
                        excused_solo_updates[cid] = stepped_plan
                        if stepped_plan.in_transit and excused_in_transit_char_ids_out is not None:
                            excused_in_transit_char_ids_out.add(cid)
                        excused_departure_events.extend(step_events)
                        continue
                end_locs[cid] = start_location_id
            elif c_trans == "move_to_neighbor" and c_target in valid_neighbor_ids:
                end_locs[cid] = str(c_target)
            else:
                end_locs[cid] = start_location_id

    member_locs_final = {**end_locs, USER_PARTY_MEMBER_ID: new_player_location_id}
    reconciled = reconcile_parties_strict_colocation(
        working_parties,
        member_locs_final,
        turn_id=turn_id,
        name_map=names,
        rng=rng,
        split_plan_transfers_out=split_transfers,
    )

    prior_by_id = {p.id: p for p in prior_parties}
    eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values())
    if eff_edges:
        rerouted_parties: list[PartyRecord] = []
        for rp in reconciled:
            prev_rp = prior_by_id.get(rp.id)
            if (
                USER_PARTY_MEMBER_ID not in rp.member_ids
                and rp.id not in excused_departed_party_ids
                and rp.movement_plan is not None
                and prev_rp is not None
                and rp.location_id != prev_rp.location_id
            ):
                next_plan = reroute_movement_plan_after_relocation(
                    rp.movement_plan,
                    rp.location_id,
                    eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=new_player_location_id,
                    world_timestamp=world_timestamp,
                )
                rerouted_parties.append(rp.model_copy(update={"movement_plan": next_plan}))
            else:
                rerouted_parties.append(rp)
        reconciled = rerouted_parties

    if updated_char_plans_out is not None and (
        prior_char_movement_plans is not None or split_transfers or excused_solo_updates
    ):
        reconciled_by_member: dict[str, PartyRecord] = {}
        for rp in reconciled:
            for mid in rp.member_ids:
                if mid != USER_PARTY_MEMBER_ID:
                    reconciled_by_member[mid] = rp

        all_cids = set(prior_char_movement_plans or {}) | set(split_transfers) | set(excused_solo_updates)
        for cid in all_cids:
            if cid in excused_solo_updates:
                updated_char_plans_out[cid] = excused_solo_updates[cid]
                continue
            cur_party = reconciled_by_member.get(cid)
            prior_plan = (prior_char_movement_plans or {}).get(cid)
            if cur_party is not None:
                if USER_PARTY_MEMBER_ID in cur_party.member_ids:
                    if prior_plan is not None:
                        updated_char_plans_out[cid] = _pause_plan_in_player_party(prior_plan)
                else:
                    if prior_plan is not None:
                        updated_char_plans_out[cid] = None
            else:
                if cid in split_transfers:
                    updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                        split_transfers[cid],
                        end_locs.get(cid, new_player_location_id),
                        eff_edges,
                        valid_location_ids=eff_valid,
                        player_location_id=new_player_location_id,
                        force_resume=True,
                        world_timestamp=world_timestamp,
                    )
                elif prior_plan is not None and prior_plan.status == "paused_in_player_party":
                    updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                        prior_plan,
                        end_locs.get(cid, start_location_id),
                        eff_edges,
                        valid_location_ids=eff_valid,
                        player_location_id=new_player_location_id,
                        force_resume=True,
                        world_timestamp=world_timestamp,
                    )
                elif (
                    prior_plan is not None
                    and eff_edges
                    and cid in end_locs
                    and end_locs[cid] != all_character_locations.get(cid, start_location_id)
                ):
                    updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                        prior_plan,
                        end_locs[cid],
                        eff_edges,
                        valid_location_ids=eff_valid,
                        player_location_id=new_player_location_id,
                        world_timestamp=world_timestamp,
                    )

    if excused_departed_party_ids_out is not None:
        excused_departed_party_ids_out.update(excused_departed_party_ids)
    if excused_departed_char_ids_out is not None:
        excused_departed_char_ids_out.update(excused_departed_char_ids)

    # Track any additional splits/formations caused by movement
    reconciled_by_id = {p.id: p for p in reconciled}
    has_split_or_travel_event = (
        event_delta is not None
        or player_moved
        or bool(excused_departure_events)
        or len(reconciled) != len(prior_parties)
        or any(pid not in reconciled_by_id for pid in prior_by_id)
        or any(
            pid not in prior_by_id
            or reconciled_by_id[pid].member_ids != prior_by_id[pid].member_ids
            or reconciled_by_id[pid].location_id != prior_by_id[pid].location_id
            for pid in reconciled_by_id
        )
    )
    if has_split_or_travel_event:
        if event_delta is None:
            event_delta = PartyEventDelta()
        event_delta.stayed_behind_ids = list(dict.fromkeys(stayed_behind_ids))
        event_delta.followed_player_ids = list(dict.fromkeys(followed_player_ids))
        if excused_departure_events:
            event_delta.movement_events.extend(excused_departure_events)
        for pid, p in reconciled_by_id.items():
            if pid not in pre_partition_working_ids and pid not in prior_by_id:
                if pid not in event_delta.formed_party_ids:
                    event_delta.formed_party_ids.append(pid)
            elif pid in prior_by_id and p.member_ids != prior_by_id[pid].member_ids:
                if pid not in event_delta.updated_party_ids:
                    event_delta.updated_party_ids.append(pid)
        for pid in prior_by_id:
            if pid not in reconciled_by_id and pid not in event_delta.disbanded_party_ids:
                event_delta.disbanded_party_ids.append(pid)

    return reconciled, end_locs, event_delta


# ---------------------------------------------------------------------------
# Manual Location Override Resolvers
# ---------------------------------------------------------------------------


def resolve_location_override_movement(
    *,
    prior_parties: Sequence[PartyRecord],
    old_loc_id: str,
    target_loc_id: str,
    all_char_locations: Mapping[str, str],
    move_mode: LocationOverrideMoveMode = "party",
    accompanying_character_ids: Sequence[str] | None = None,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None = None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None = None,
    world_timestamp: str | None = None,
) -> tuple[list[PartyRecord], dict[str, str], set[str]]:
    """Compute new NPC locations and reconciled parties for a player location override."""
    co_party_npcs = get_co_located_player_party_npcs(prior_parties, old_loc_id)
    in_transit_ids = get_in_transit_character_ids(prior_parties)
    for cid, c_plan in (prior_char_movement_plans or {}).items():
        if c_plan is not None and c_plan.in_transit:
            in_transit_ids.add(cid)

    co_party_set = {
        cid
        for cid in co_party_npcs
        if all_char_locations.get(cid, old_loc_id) == old_loc_id and cid not in in_transit_ids
    }

    moving_npcs: set[str] = set()
    if move_mode == "party":
        moving_npcs = set(co_party_set)
    elif move_mode == "alone":
        moving_npcs = set()
    elif move_mode == "subset":
        for cid in accompanying_character_ids or []:
            if cid not in co_party_set:
                raise ValueError(
                    f"Character '{cid}' is not a co-located member of your current party."
                )
            moving_npcs.add(cid)
    else:
        raise ValueError(f"Unsupported move_mode '{move_mode}'.")

    end_locs = dict(all_char_locations)
    for cid in moving_npcs:
        end_locs[cid] = target_loc_id

    split_transfers: dict[str, MovementPlan] = {}
    member_locs = {**end_locs, USER_PARTY_MEMBER_ID: target_loc_id}
    reconciled_raw = reconcile_parties_strict_colocation(
        prior_parties,
        member_locs,
        turn_id=turn_id,
        name_map=name_map,
        rng=rng,
        split_plan_transfers_out=split_transfers,
    )

    eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values()) | {target_loc_id}
    eff_edges = edges or ()

    reconciled: list[PartyRecord] = []
    reconciled_member_ids: set[str] = set()
    npc_party_member_ids: set[str] = set()
    for rp in reconciled_raw:
        if USER_PARTY_MEMBER_ID in rp.member_ids:
            reconciled.append(rp)
            reconciled_member_ids.update(rp.member_ids)
            continue
        npc_party_member_ids.update(rp.member_ids)
        p_plan = rp.movement_plan
        if p_plan is not None and not p_plan.in_transit:
            if rp.location_id == target_loc_id and p_plan.status in ("moving", "dwelling", "paused_on_scene"):
                if p_plan.mode == "routine" and world_timestamp:
                    p_plan = reroute_movement_plan_after_relocation(
                        p_plan,
                        rp.location_id,
                        eff_edges,
                        valid_location_ids=eff_valid,
                        player_location_id=target_loc_id,
                        world_timestamp=world_timestamp,
                    )
                elif p_plan.status in ("moving", "dwelling"):
                    p_plan = p_plan.model_copy(update={"status": "paused_on_scene"})
            elif old_loc_id != target_loc_id and rp.location_id != target_loc_id and p_plan.status == "paused_on_scene":
                if p_plan.mode == "routine":
                    if world_timestamp:
                        p_plan = reroute_movement_plan_after_relocation(
                            p_plan,
                            rp.location_id,
                            eff_edges,
                            valid_location_ids=eff_valid,
                            player_location_id=target_loc_id,
                            world_timestamp=world_timestamp,
                        )
                    else:
                        p_plan = p_plan.model_copy(
                            update={
                                "status": "dwelling",
                                "delayed_target_location_id": None,
                                "delayed_target_time": None,
                                "delayed_label": None,
                                "intended_departure_time": None,
                                "late_by_minutes": 0,
                            }
                        )
                else:
                    cur_goal = (
                        p_plan.target_location_ids[p_plan.target_index]
                        if 0 <= p_plan.target_index < len(p_plan.target_location_ids)
                        else None
                    )
                    if eff_edges and p_plan.dwell_remaining_minutes <= 1e-9 and (
                        len(p_plan.waypoints) < 2 or rp.location_id == cur_goal
                    ):
                        p_plan = reroute_movement_plan_after_relocation(
                            p_plan,
                            rp.location_id,
                            eff_edges,
                            valid_location_ids=eff_valid,
                            player_location_id=target_loc_id,
                            world_timestamp=world_timestamp,
                        )
                    else:
                        p_plan = p_plan.model_copy(
                            update={"status": "dwelling" if p_plan.dwell_remaining_minutes > 1e-9 else "moving"}
                        )
        reconciled.append(rp.model_copy(update={"movement_plan": p_plan}))
        reconciled_member_ids.update(rp.member_ids)

    if updated_char_plans_out is not None:
        for npc_cid in npc_party_member_ids:
            if (prior_char_movement_plans or {}).get(npc_cid) is not None:
                updated_char_plans_out[npc_cid] = None
        all_solo_cids = set(prior_char_movement_plans or {}) | set(split_transfers) | set(end_locs)
        for cid in all_solo_cids:
            if cid in reconciled_member_ids:
                continue
            if cid in split_transfers:
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    split_transfers[cid],
                    end_locs.get(cid, old_loc_id),
                    eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=target_loc_id,
                    force_resume=True,
                    world_timestamp=world_timestamp,
                )
                continue
            prior_plan = (prior_char_movement_plans or {}).get(cid)
            if prior_plan is None:
                continue
            c_loc = end_locs.get(cid, old_loc_id)
            if prior_plan.status == "paused_in_player_party":
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    prior_plan,
                    c_loc,
                    eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=target_loc_id,
                    force_resume=True,
                    world_timestamp=world_timestamp,
                )
            elif not prior_plan.in_transit:
                if c_loc == target_loc_id and prior_plan.status in ("moving", "dwelling", "paused_on_scene"):
                    if prior_plan.mode == "routine" and world_timestamp:
                        updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                            prior_plan,
                            c_loc,
                            eff_edges,
                            valid_location_ids=eff_valid,
                            player_location_id=target_loc_id,
                            world_timestamp=world_timestamp,
                        )
                    elif prior_plan.status in ("moving", "dwelling"):
                        updated_char_plans_out[cid] = prior_plan.model_copy(update={"status": "paused_on_scene"})
                elif old_loc_id != target_loc_id and c_loc != target_loc_id and prior_plan.status == "paused_on_scene":
                    if prior_plan.mode == "routine":
                        if world_timestamp:
                            updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                                prior_plan,
                                c_loc,
                                eff_edges,
                                valid_location_ids=eff_valid,
                                player_location_id=target_loc_id,
                                world_timestamp=world_timestamp,
                            )
                        else:
                            updated_char_plans_out[cid] = prior_plan.model_copy(
                                update={
                                    "status": "dwelling",
                                    "delayed_target_location_id": None,
                                    "delayed_target_time": None,
                                    "delayed_label": None,
                                    "intended_departure_time": None,
                                    "late_by_minutes": 0,
                                }
                            )
                    else:
                        cur_goal = (
                            prior_plan.target_location_ids[prior_plan.target_index]
                            if 0 <= prior_plan.target_index < len(prior_plan.target_location_ids)
                            else None
                        )
                        if eff_edges and prior_plan.dwell_remaining_minutes <= 1e-9 and (
                            len(prior_plan.waypoints) < 2 or c_loc == cur_goal
                        ):
                            updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                                prior_plan,
                                c_loc,
                                eff_edges,
                                valid_location_ids=eff_valid,
                                player_location_id=target_loc_id,
                                world_timestamp=world_timestamp,
                            )
                        else:
                            updated_char_plans_out[cid] = prior_plan.model_copy(
                                update={
                                    "status": "dwelling" if prior_plan.dwell_remaining_minutes > 1e-9 else "moving"
                                }
                            )

    return reconciled, end_locs, moving_npcs


def resolve_character_location_override(
    *,
    prior_parties: Sequence[PartyRecord],
    character_id: str,
    target_location_id: str,
    active_location_id: str,
    all_char_locations: Mapping[str, str],
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    split_plan_transfers_out: dict[str, MovementPlan] | None = None,
    world_timestamp: str | None = None,
) -> list[PartyRecord]:
    """Update a single NPC's location and strictly reconcile parties without touching player location."""
    end_locs = dict(all_char_locations)
    end_locs[character_id] = target_location_id
    member_locs = {**end_locs, USER_PARTY_MEMBER_ID: active_location_id}
    raw_transfers: dict[str, MovementPlan] = {}
    reconciled_raw = reconcile_parties_strict_colocation(
        prior_parties,
        member_locs,
        turn_id=turn_id,
        name_map=name_map,
        rng=rng,
        split_plan_transfers_out=raw_transfers,
    )
    eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values())
    eff_edges = edges or ()
    reconciled: list[PartyRecord] = []
    for rp in reconciled_raw:
        if (
            USER_PARTY_MEMBER_ID not in rp.member_ids
            and rp.movement_plan is not None
            and not rp.movement_plan.in_transit
            and rp.location_id == active_location_id
            and rp.movement_plan.status in ("moving", "dwelling", "paused_on_scene")
        ):
            if rp.movement_plan.mode == "routine" and world_timestamp:
                next_rp_plan = reroute_movement_plan_after_relocation(
                    rp.movement_plan,
                    rp.location_id,
                    eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=active_location_id,
                    world_timestamp=world_timestamp,
                )
                rp = rp.model_copy(update={"movement_plan": next_rp_plan})
            elif rp.movement_plan.status in ("moving", "dwelling"):
                rp = rp.model_copy(update={"movement_plan": rp.movement_plan.model_copy(update={"status": "paused_on_scene"})})
        reconciled.append(rp)
    if split_plan_transfers_out is not None and raw_transfers:
        for cid, t_plan in raw_transfers.items():
            rerouted = reroute_movement_plan_after_relocation(
                t_plan,
                end_locs.get(cid, target_location_id),
                eff_edges,
                valid_location_ids=eff_valid,
                player_location_id=active_location_id,
                force_resume=True,
                world_timestamp=world_timestamp,
            )
            if rerouted is not None:
                split_plan_transfers_out[cid] = rerouted
    return reconciled


# ---------------------------------------------------------------------------
# /party Slash Command Parsing & Strict Validation
# ---------------------------------------------------------------------------


def is_party_slash_command(raw_text: str) -> bool:
    """Return True if raw_text begins with /party (standalone or with arguments)."""
    trimmed = (raw_text or "").strip()
    return bool(re.match(r"^/party(?=\s|$)", trimmed, flags=re.IGNORECASE))


def _match_at_target_prefix(
    body_after_at: str,
    characters: Sequence[CharacterRecord],
) -> tuple[CharacterRecord | None, str, str | None]:
    """Match the longest character name (or unambiguous first name) after '@'.

    Returns (matched_character, remaining_text, error_message).
    """
    candidates_sorted = sorted(
        characters,
        key=lambda c: len(c.name.strip()),
        reverse=True,
    )
    body_low = body_after_at.lower()

    # 1. Exact full-name prefix match (longest first)
    for ch in candidates_sorted:
        cname = ch.name.strip()
        if not cname:
            continue
        clen = len(cname)
        if body_low.startswith(cname.lower()):
            if clen == len(body_after_at) or (
                body_after_at[clen].isspace() or body_after_at[clen] in ",;:"
            ):
                rest = body_after_at[clen:].lstrip(" ,;:\t")
                return ch, rest, None

    # 2. First-token match (if unambiguous across campaign roster)
    tok_match = re.match(r"^([^\s,;:@]+)(.*)$", body_after_at, flags=re.DOTALL)
    token = tok_match.group(1) if tok_match else ""
    rest_after_token = (tok_match.group(2) if tok_match else "").lstrip(" ,;:\t")
    token_low = token.lower()
    if token_low:
        first_matches = [
            ch
            for ch in characters
            if ch.name.strip().split()
            and ch.name.strip().split()[0].lower() == token_low
        ]
        if len(first_matches) == 1:
            return first_matches[0], rest_after_token, None
        if len(first_matches) > 1:
            names_list = ", ".join(c.name for c in first_matches)
            return (
                None,
                "",
                f"Ambiguous character name '@{token}' (matches {names_list}); use the full @Full Name.",
            )

    bad_label = token or body_after_at.split()[0] if body_after_at.strip() else ""
    return (
        None,
        "",
        f"Unknown character '@{bad_label}' — use @ autocomplete to pick an exact character.",
    )


def _extract_chained_at_targets(
    body: str,
    characters: Sequence[CharacterRecord],
) -> tuple[list[CharacterRecord], str | None, str | None]:
    """Consume consecutive leading @Character mentions and return (targets, trailing_msg, error)."""
    targets: list[CharacterRecord] = []
    seen_ids: set[str] = set()
    cursor = body.lstrip()

    while cursor.startswith("@"):
        matched, rest, err = _match_at_target_prefix(cursor[1:], characters)
        if err is not None:
            return [], None, err
        assert matched is not None
        if matched.id not in seen_ids:
            seen_ids.add(matched.id)
            targets.append(matched)
        cursor = rest.lstrip()

    trailing = cursor.strip() or None
    return targets, trailing, None


def parse_party_slash_command(
    raw_text: str,
    *,
    all_characters: Sequence[CharacterRecord],
    present_character_ids: set[str],
    active_parties: Sequence[PartyRecord],
    location_name_by_id: Mapping[str, str] | None = None,
    char_locations: Mapping[str, str] | None = None,
) -> tuple[PartyActionSpec | None, str | None]:
    """Parse /party commands strictly without falling back to invite-all on bad targets.

    Returns (PartyActionSpec, error_message). Exactly one is non-None on valid/invalid /party commands.
    Returns (None, None) if raw_text is not a /party command.
    """
    if not is_party_slash_command(raw_text):
        return None, None

    trimmed = raw_text.strip()
    after_cmd = trimmed[len("/party") :].lstrip()
    player_party = get_player_party(active_parties)
    party_member_ids = (
        set(player_party.member_ids) - {USER_PARTY_MEMBER_ID}
        if player_party
        else set()
    )

    if not after_cmd:
        # Bare /party -> invite all eligible co-located NPCs
        eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
        if not present_character_ids:
            return None, "No characters are present in this location to invite."
        if not eligible:
            return None, "Everyone present in this location is already in your party."
        return PartyActionSpec(kind="invite", target_character_ids=eligible, source="slash_command"), None

    sub_match = re.match(r"^(leave|kick|disband|invite)(?=\s|$)(.*)$", after_cmd, flags=re.I | re.DOTALL)
    sub_cmd = sub_match.group(1).lower() if sub_match else "invite"
    rest_body = sub_match.group(2).lstrip() if sub_match else after_cmd

    if sub_cmd == "leave":
        if player_party is None:
            return None, "You are not currently in a party."
        msg = rest_body.strip() or None
        return PartyActionSpec(kind="leave", target_character_ids=[], message=msg, source="slash_command"), None

    if sub_cmd == "disband":
        if player_party is None:
            return None, "You are not currently in a party."
        msg = rest_body.strip() or None
        return PartyActionSpec(kind="disband", target_character_ids=[], message=msg, source="slash_command"), None

    if sub_cmd == "kick":
        if player_party is None:
            return None, "You are not currently in a party."
        if not rest_body.startswith("@"):
            return None, "Specify which companion to remove using /party kick @Character Name."
        targets, trailing_msg, err = _extract_chained_at_targets(rest_body, all_characters)
        if err is not None:
            return None, err
        if not targets:
            return None, "Specify at least one @Character Name to remove from your party."
        for ch in targets:
            if ch.id not in party_member_ids:
                return None, f"{ch.name} is not currently in your party."
        return (
            PartyActionSpec(
                kind="kick",
                target_character_ids=[ch.id for ch in targets],
                message=trailing_msg,
                source="slash_command",
            ),
            None,
        )

    # sub_cmd == "invite" (explicit `/party invite ...` or `/party ...`)
    if not rest_body:
        eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
        if not present_character_ids:
            return None, "No characters are present in this location to invite."
        if not eligible:
            return None, "Everyone present in this location is already in your party."
        return PartyActionSpec(kind="invite", target_character_ids=eligible, source="slash_command"), None

    if rest_body.startswith("@"):
        targets, trailing_msg, err = _extract_chained_at_targets(rest_body, all_characters)
        if err is not None:
            return None, err
        if not targets:
            return None, "Specify a valid @Character Name to invite."
        for ch in targets:
            if ch.id in party_member_ids:
                return None, f"{ch.name} is already in your party."
            if ch.id not in present_character_ids:
                loc_id = (char_locations or {}).get(ch.id)
                loc_label = (location_name_by_id or {}).get(loc_id, "") if loc_id else ""
                loc_suffix = f" (currently in {loc_label})" if loc_label else ""
                return None, f"{ch.name} is not present in this location{loc_suffix} to invite."
        return (
            PartyActionSpec(
                kind="invite",
                target_character_ids=[ch.id for ch in targets],
                message=trailing_msg,
                source="slash_command",
            ),
            None,
        )

    # Invite all present non-party NPCs with pitch message
    eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
    if not present_character_ids:
        return None, "No characters are present in this location to invite."
    if not eligible:
        return None, "Everyone present in this location is already in your party."
    return (
        PartyActionSpec(
            kind="invite",
            target_character_ids=eligible,
            message=rest_body.strip() or None,
            source="slash_command",
        ),
        None,
    )


def validate_party_action(
    action: PartyActionSpec,
    *,
    all_characters: Sequence[CharacterRecord],
    present_character_ids: set[str],
    active_parties: Sequence[PartyRecord],
) -> PartyActionSpec:
    """Validate and normalize an explicit PartyActionSpec against live room and party state."""
    char_by_id = {c.id: c for c in all_characters}
    player_party = get_player_party(active_parties)
    party_member_ids = (
        set(player_party.member_ids) - {USER_PARTY_MEMBER_ID}
        if player_party
        else set()
    )

    if action.kind in ("leave", "disband"):
        if player_party is None:
            raise ValueError("You are not currently in a party.")
        return action.model_copy(update={"target_character_ids": []})

    if action.kind == "kick":
        if player_party is None:
            raise ValueError("You are not currently in a party.")
        if not action.target_character_ids:
            raise ValueError("Specify at least one party member to remove.")
        for tid in action.target_character_ids:
            if tid not in party_member_ids:
                label = char_by_id[tid].name if tid in char_by_id else tid
                raise ValueError(f"{label} is not currently in your party.")
        return action

    # kind == "invite"
    if action.target_character_ids:
        for tid in action.target_character_ids:
            if tid not in char_by_id:
                raise ValueError(f"Unknown campaign character '{tid}'.")
            if tid in party_member_ids:
                raise ValueError(f"{char_by_id[tid].name} is already in your party.")
            if tid not in present_character_ids:
                raise ValueError(f"{char_by_id[tid].name} is not present in this location.")
        return action

    eligible = [c.id for c in all_characters if c.id in present_character_ids and c.id not in party_member_ids]
    if not eligible:
        if not present_character_ids:
            raise ValueError("No characters are present in this location to invite.")
        raise ValueError("Everyone present in this location is already in your party.")
    return action.model_copy(update={"target_character_ids": eligible})


def synthesize_party_action_message(
    action: PartyActionSpec,
    name_map: Mapping[str, str] | None = None,
) -> str:
    """Build a concise user-facing turn message summarizing a /party command or modal action."""
    names = name_map or {}
    target_labels = [names.get(cid, cid) for cid in action.target_character_ids]
    pitch = f" — \"{action.message}\"" if action.message else ""

    if action.kind == "invite":
        if target_labels:
            return f"[Party Invite to {', '.join(target_labels)}]{pitch}"
        return f"[Party Invite to everyone here]{pitch}"
    if action.kind == "leave":
        return f"[Leave Party]{pitch}"
    if action.kind == "kick":
        who = ", ".join(target_labels) if target_labels else "companion"
        return f"[Dismissed {who} from Party]{pitch}"
    return f"[Disband Party]{pitch}"


# ---------------------------------------------------------------------------
# Phase 3 & Zone 4 Context Renderers (Zero Raw Floats, Zero Zone 1 Leakage)
# ---------------------------------------------------------------------------


def _describe_care_edge_qualitative(rel_edge: object | None) -> str:
    """Summarize a CARE RelEdge cleanly without leaking raw numeric floats."""
    if rel_edge is None:
        return "Neutral acquaintance"
    warmth = float(getattr(rel_edge, "warmth", 0.0))
    trust = float(getattr(rel_edge, "trust", 0.35))
    grievance = float(getattr(rel_edge, "grievance", 0.0))

    warm_label = (
        "Close warmth" if warmth >= 0.5
        else "Warm" if warmth >= 0.2
        else "Hostile" if warmth <= -0.35
        else "Guarded" if warmth < -0.05
        else "Steady"
    )
    trust_label = (
        "High trust" if trust >= 0.72
        else "Solid trust" if trust >= 0.55
        else "Low trust" if trust < 0.30
        else "Uncertain trust"
    )
    griev_note = ", unresolved grievance" if grievance >= 0.35 else ""
    return f"{warm_label} / {trust_label}{griev_note}"


def build_party_invite_roll_directives(
    outcome_tier: CanonicalOutcomeTier,
    *,
    character_name: str,
    player_name: str | None = None,
) -> tuple[str, str]:
    """Return (plan_directive, narrative_directive) with unambiguous player-sided weighted-persuasion polarity."""
    player_label = (player_name or "Player").strip() or "Player"
    char_label = (character_name or "target").strip() or "target"

    if outcome_tier == "Critical Success":
        plan = (
            f"{player_label}'s recruitment pitch lands with extraordinary persuasive force and credibility; "
            f"weigh strongly toward `party_invite_decision='accept'` unless an unbreakable core boundary, "
            f"deep hostility, or absolute loyalty conflict makes joining {player_label} impossible."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} lands with extraordinary force (Critical Success), "
            f"strongly pulling {char_label} toward accepting the party invitation."
        )
    elif outcome_tier == "Clean Success":
        plan = (
            f"{player_label}'s recruitment pitch is genuinely persuasive and credible; "
            f"weigh positively toward `party_invite_decision='accept'` when compatible with current trust, motives, and loyalties."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} lands cleanly (Clean Success), "
            f"giving {char_label} genuine reason to accept if motives align."
        )
    elif outcome_tier == "Simple Failure":
        plan = (
            f"{player_label}'s recruitment pitch falls flat without causing offense; "
            f"rely on existing trust, motives, and loyalties (lean toward `party_invite_decision='refuse'` unless already inclined to join)."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} falls flat without offense (Simple Failure), "
            f"gaining no extra leverage over {char_label}'s existing stance."
        )
    elif outcome_tier == "Failure with Consequences":
        plan = (
            f"{player_label}'s recruitment pitch lands clumsily, raising skepticism or friction; "
            f"weigh strongly toward `party_invite_decision='refuse'` unless overwhelming self-interest overrides {char_label}'s misgivings."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} falters awkwardly (Failure with Consequences), "
            f"provoking skepticism or friction against joining."
        )
    else:  # Critical Failure
        plan = (
            f"{player_label}'s recruitment pitch backfires badly, provoking sharp distrust or irritation; "
            f"weigh heavily toward `party_invite_decision='refuse'`."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} backfires badly (Critical Failure), "
            f"triggering sharp distrust or refusal."
        )
    return plan, narr


def _format_routine_schedule_cue_line(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    subject_prefix: str,
) -> str | None:
    """Format an upcoming or overdue Mode 2 schedule-pressure cue with strict secret redaction."""
    if plan is None or plan.mode != "routine" or plan.in_transit or not plan.routine_entries:
        return None
    if plan.status == "paused_in_player_party":
        return None

    loc_names = location_names or {}
    if world_timestamp:
        cue = evaluate_routine_schedule_state(
            plan,
            current_location_id=current_location_id,
            world_timestamp=world_timestamp,
            edges=world_edges,
            non_secret_reachable_ids=non_secret_reachable_location_ids,
        )
        if cue.cue_kind == "none" or cue.is_at_target_room:
            return None
        cue_kind = cue.cue_kind
        target_loc_id = cue.target_location_id
        target_time = cue.target_time or ""
        label = cue.label
        dep_hhmm = cue.intended_departure_time
        late_mins = cue.late_by_minutes
        approaching_mins = cue.approaching_minutes
        is_secret = cue.is_secret_target
    elif plan.late_by_minutes > 0 and plan.delayed_target_time:
        # Fallback for callers passing pre-computed delayed fields without world_timestamp
        raw_loc = plan.delayed_target_location_id
        is_secret = bool(
            not raw_loc
            or raw_loc == SECRET_ROUTINE_LOCATION_SENTINEL
            or (
                non_secret_reachable_location_ids is not None
                and raw_loc not in non_secret_reachable_location_ids
            )
        )
        cue_kind = "overdue"
        target_loc_id = None if is_secret else raw_loc
        target_time = plan.delayed_target_time
        label = None if is_secret else plan.delayed_label
        dep_hhmm = plan.intended_departure_time
        late_mins = plan.late_by_minutes
        approaching_mins = None
    else:
        return None

    safe_prefix = html.escape(subject_prefix, quote=False)
    if is_secret or not target_loc_id:
        dest_obj = f"an urgent engagement — due by {target_time}"
        dest_late = "an urgent engagement"
    else:
        loc_label = html.escape(loc_names.get(target_loc_id, target_loc_id), quote=False)
        safe_label = html.escape(label, quote=False) if label else None
        if safe_label:
            dest_obj = f"{safe_label} at {loc_label} — due by {target_time}"
            dest_late = f"{safe_label} at {loc_label}"
        else:
            dest_obj = f"Go to {loc_label} — due by {target_time}"
            dest_late = loc_label

    if cue_kind == "upcoming":
        dep_hint = (
            "departing now"
            if (approaching_mins is not None and approaching_mins <= 0)
            else f"depart in ~{approaching_mins}m"
        )
        dep_time_suffix = f" (leave by {dep_hhmm}, {dep_hint})" if dep_hhmm else f" ({dep_hint})"
        return f"{safe_prefix} {dest_obj}{dep_time_suffix}."

    dep_clause = f", intended departure {dep_hhmm}" if dep_hhmm else ""
    return (
        f"{safe_prefix} Running {late_mins}m late for {dest_late} "
        f"(due by {target_time}{dep_clause})."
    )


def render_cognition_party_context(
    *,
    character_id: str,
    character_name: str,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    pre_turn: PreTurnAnalysis,
    character_name_map: Mapping[str, str],
    character_state: CharacterStateSnapshot | None = None,
    persona_name: str | None = None,
    world_timestamp: str | None = None,
    world_edges: Sequence[LocationEdge] = (),
    location_names: Mapping[str, str] | None = None,
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    choice_resolution: ChoiceResolution | None = None,
    leader_excusing_self: bool = False,
    leader_excuse_eligible: bool = False,
) -> str:
    """Render concise party membership, Mode 2 schedule cues, invite, and travel guidance for Phase 3."""
    sections: list[str] = []
    player_label = (persona_name or "Player").strip() or "Player"
    char_party = find_member_party(active_parties, character_id)

    # 1. Current party allegiance note
    if char_party is not None and char_party.location_id == active_location_id:
        if USER_PARTY_MEMBER_ID in char_party.member_ids:
            others = [
                character_name_map.get(m, m)
                for m in char_party.member_ids
                if m not in (USER_PARTY_MEMBER_ID, character_id)
            ]
            with_str = f" with {player_label}" + (f" and {', '.join(others)}" if others else "")
            sections.append(
                f"Party Status: You are traveling in {player_label}'s party{with_str} (leader: {player_label})."
            )
        else:
            leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
            others = [
                character_name_map.get(m, m)
                for m in char_party.member_ids
                if m != character_id
            ]
            role_note = "You are the LEADER of this group." if char_party.leader_id == character_id else f"Leader: {leader_label}."
            sections.append(
                f"Party Status: You belong to NPC party '{char_party.name or 'Group'}' alongside {', '.join(others)}. {role_note}"
            )
    else:
        sections.append(f"Party Status: You are NOT in {player_label}'s party (independent actor here).")

    # 1.5 Derived Mode 2 Schedule Reminder / Schedule Pressure (never clobbers arc_objective or shared_goal)
    if char_party is not None and char_party.location_id == active_location_id:
        if USER_PARTY_MEMBER_ID not in char_party.member_ids:
            routine_line = _format_routine_schedule_cue_line(
                char_party.movement_plan,
                current_location_id=char_party.location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                location_names=location_names,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                subject_prefix=f"Group Schedule ({char_party.name or 'Group'}):",
            )
            if routine_line:
                sections.append(
                    "<routine_schedule>\n"
                    f"- {routine_line}\n"
                    "- React naturally to your schedule urgency while preserving prior goals.\n"
                    "</routine_schedule>"
                )
    elif character_state is not None and char_party is None:
        routine_line = _format_routine_schedule_cue_line(
            character_state.movement_plan,
            current_location_id=character_state.current_location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            location_names=location_names,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            subject_prefix="Personal Schedule:",
        )
        if routine_line:
            sections.append(
                "<routine_schedule>\n"
                f"- {routine_line}\n"
                "- React naturally to your personal schedule urgency while preserving prior goals.\n"
                "</routine_schedule>"
            )

    # 2. Party action context (invite / leave / kick / disband)
    p_action = pre_turn.party_action
    if p_action is not None:
        if p_action.kind == "invite":
            pitch_line = f'Invitation Message from {player_label}: "{p_action.message}"\n' if p_action.message else ""
            if character_id in p_action.target_character_ids:
                loyalty_block = ""
                if char_party is not None and USER_PARTY_MEMBER_ID not in char_party.member_ids:
                    companions = [m for m in char_party.member_ids if m != character_id]
                    care_relations = (
                        character_state.care_state.relations
                        if character_state and character_state.care_state
                        else {}
                    )
                    comp_lines = [
                        f"  - {character_name_map.get(mid, mid)} "
                        f"({'Leader' if mid == char_party.leader_id else 'Member'}: "
                        f"{_describe_care_edge_qualitative(care_relations.get(mid))})"
                        for mid in companions
                    ]
                    loyalty_block = (
                        f"EXISTING NPC-PARTY LOYALTY CONTEXT:\n"
                        f"- You are currently committed to '{char_party.name or 'Group'}' (leader: "
                        f"{'YOU' if char_party.leader_id == character_id else character_name_map.get(char_party.leader_id, char_party.leader_id)}).\n"
                        + "\n".join(comp_lines)
                        + "\n- CRITICAL: Accepting this invitation means LEAVING your current companions behind.\n"
                    )
                sections.append(
                    "<party_invite_evaluation>\n"
                    f"{player_label} is inviting {character_name} to join their traveling party.\n"
                    f"{pitch_line}"
                    f"{loyalty_block}"
                    "ANTI-SYCOPHANCY DECISION PROTOCOL (Required field `party_invite_decision`):\n"
                    f"- Evaluate authentically from <internal_affective_state>, Trust/Warmth/Grievance toward {player_label}, "
                    "your Core Drive, Core Fear, active goals/obligations here, any persuasion roll tier, and existing party loyalty.\n"
                    f"- ROLL POLARITY (Weighted Persuasion): Any persuasion check above measures how effectively {player_label}'s pitch landed "
                    "(Success / Critical Success pulls toward `accept`; Failure / Critical Failure pulls toward `refuse`), NOT your willpower to resist. "
                    "Strong persuasion sways neutral or skeptical characters toward accepting, though deep hostility or unbreakable boundaries can still refuse.\n"
                    "- Set `party_invite_decision='refuse'` whenever distrust, grievances, conflicting motives, loyalty to your "
                    "current companions/post, or a failed persuasion check outweighs the pitch. Do NOT blindly appease the player.\n"
                    "- Set `party_invite_decision='accept'` when trust, leverage, survival, or a persuasive roll genuinely justifies joining.\n"
                    "</party_invite_evaluation>"
                )
            else:
                invited_names = ", ".join(character_name_map.get(t, t) for t in p_action.target_character_ids)
                sections.append(
                    f"Scene Party Event: {player_label} invited {invited_names} to join a party. "
                    f"{pitch_line.strip()} React naturally from your perspective."
                )
        elif p_action.kind == "leave":
            pitch_line = f' Parting words: "{p_action.message}".' if p_action.message else ""
            if char_party is not None and USER_PARTY_MEMBER_ID in char_party.member_ids:
                remaining_npcs = [m for m in char_party.member_ids if m != USER_PARTY_MEMBER_ID]
                group_note = (
                    "The remaining companions stay together as a separate NPC group."
                    if len(remaining_npcs) >= 2
                    else "Your partnership with the player has ended."
                )
                sections.append(
                    f"<party_event type=\"leave\">{player_label} has unilaterally chosen to leave your party.{pitch_line} "
                    f"{group_note} Process the emotional and tactical impact honestly.</party_event>"
                )
        elif p_action.kind == "kick":
            kicked_names = ", ".join(character_name_map.get(t, t) for t in p_action.target_character_ids)
            pitch_line = f' Reason/words given: "{p_action.message}".' if p_action.message else ""
            if character_id in p_action.target_character_ids:
                sections.append(
                    f"<party_event type=\"kick\">{player_label} just kicked YOU out of the party.{pitch_line} "
                    "Reflect your genuine emotional reaction, pride, grievance, or relief.</party_event>"
                )
            else:
                sections.append(
                    f"<party_event type=\"kick\">{player_label} removed {kicked_names} from the party.{pitch_line}</party_event>"
                )
        elif p_action.kind == "disband":
            pitch_line = f' Parting words: "{p_action.message}".' if p_action.message else ""
            sections.append(
                f"<party_event type=\"disband\">{player_label} just formally disbanded the party.{pitch_line} "
                "Reflect your genuine reaction to going your separate ways.</party_event>"
            )

    # 3. Spatial travel_intent guidance (moving turn OR overdue Mode 2 stay turn)
    if pre_turn.spatial_intent != "stay":
        dest_hint = pre_turn.target_location_hint or "another location"
        if char_party is not None and char_party.location_id == active_location_id:
            if USER_PARTY_MEMBER_ID in char_party.member_ids:
                sections.append(
                    f"<travel_intent_guidance>You are in {player_label}'s party while they attempt to travel to '{dest_hint}'. "
                    "Set `travel_intent='default'` to move together as part of the party, OR `travel_intent='stay_behind'` "
                    "ONLY if you deliberately split off to remain behind (or were explicitly told to wait here).</travel_intent_guidance>"
                )
            elif char_party.leader_id != character_id:
                leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
                sections.append(
                    f"<travel_intent_guidance>You follow your NPC party leader {leader_label}, not {player_label}. "
                    "Set `travel_intent='default'` to stay with your group, `'follow_player'` to break toward "
                    f"{player_label}'s destination '{dest_hint}', or `'stay_behind'` to stay put.</travel_intent_guidance>"
                )
            else:
                sections.append(
                    f"<travel_intent_guidance>As leader of an independent NPC group (NOT in {player_label}'s party), "
                    f"you stay put (`travel_intent='default'`) unless you actively decide to follow {player_label} "
                    "(`travel_intent='follow_player'`).</travel_intent_guidance>"
                )
        else:
            sections.append(
                f"<travel_intent_guidance>You are NOT in {player_label}'s party as they move toward '{dest_hint}'. "
                "You remain here in this room (`travel_intent='default'`) unless your own goals compel you to "
                "follow them (`travel_intent='follow_player'`).</travel_intent_guidance>"
            )
    else:
        allowed_intents = resolve_character_travel_intent_enum(
            character_id,
            active_parties,
            active_location_id,
            player_moving=False,
            is_narrator=False,
            pre_turn=pre_turn,
            choice_resolution=choice_resolution,
            character_state=character_state,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            valid_location_ids=valid_location_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            leader_excusing_self=leader_excusing_self,
            leader_excuse_eligible=leader_excuse_eligible,
        )
        if allowed_intents and "excuse_self" in allowed_intents:
            eff_plan = (
                char_party.movement_plan
                if char_party is not None
                else (character_state.movement_plan if character_state is not None else None)
            )
            _, cue = is_unit_eligible_for_excused_departure(
                eff_plan,
                current_location_id=active_location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                valid_location_ids=valid_location_ids,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            )
            late_m = cue.late_by_minutes if cue is not None else EXCUSED_DEPARTURE_MIN_LATE_MINUTES
            loc_names = location_names or {}
            if cue is None or cue.is_secret_target or not cue.target_location_id:
                dest_desc = "an urgent engagement"
            else:
                loc_str = loc_names.get(cue.target_location_id, cue.target_location_id)
                dest_desc = f"{cue.label} at {loc_str}" if cue.label else loc_str
            role_phrase = (
                f"As leader of '{char_party.name or 'Group'}', you and your group are"
                if char_party is not None
                else "On your personal schedule, you are"
            )
            sections.append(
                "<excused_departure_option>\n"
                f"{role_phrase} {late_m}m overdue for {dest_desc}.\n"
                "- Weigh the current conversation/urgency against your obligation. "
                "If this exchange is stalling or the obligation matters more, set `travel_intent='excuse_self'` "
                "and commit your <plan> to politely/urgently excusing yourself and stepping out now.\n"
                "- Otherwise set `travel_intent='default'` to stay in the room for now.\n"
                "</excused_departure_option>"
            )
        elif allowed_intents and "stay_behind" in allowed_intents and char_party is not None:
            leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
            if leader_excusing_self:
                sections.append(
                    f"<travel_intent_guidance>Your NPC group leader {leader_label} is excusing themselves to leave now on schedule. "
                    "Set `travel_intent='default'` to depart together with your leader, OR `travel_intent='stay_behind'` "
                    "ONLY if you deliberately choose to remain behind here alone.</travel_intent_guidance>"
                )
            else:
                sections.append(
                    f"<travel_intent_guidance>Your NPC group leader {leader_label} is running overdue and may excuse themselves to depart. "
                    "Set `travel_intent='default'` to stay aligned with your group, OR `travel_intent='stay_behind'` "
                    "ONLY if you intend to split off and remain behind should they leave.</travel_intent_guidance>"
                )

    return "\n".join(sections)


def render_zone4_party_and_movement_blocks(
    *,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    active_location_name: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    established_cognitions: Mapping[str, CognitionBlock] | None = None,
    character_name_map: Mapping[str, str] | None = None,
    persona_name: str | None = None,
    character_states: Mapping[str, CharacterStateSnapshot] | None = None,
    world_timestamp: str | None = None,
    world_edges: Sequence[LocationEdge] = (),
    location_names: Mapping[str, str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
) -> str:
    """Render conditional Zone 4 <active_parties>, <schedule_pressure>, party events, and <movement_resolution> directives."""
    blocks: list[str] = []
    names = {c.id: c.name for c in present_characters}
    if character_name_map:
        names.update(character_name_map)
    player_label = (persona_name or "Player").strip() or "Player"
    cogs = established_cognitions or {}

    # 1. Active parties in current room (strictly in Zone 4, never Zone 1, excluding in-transit)
    co_located_parties = [
        p
        for p in active_parties
        if p.location_id == active_location_id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    ]
    if co_located_parties:
        p_lines: list[str] = []
        for p in co_located_parties:
            kind_tag = "player_party" if USER_PARTY_MEMBER_ID in p.member_ids else "npc_party"
            members_str = html.escape(
                ", ".join(
                    player_label if m == USER_PARTY_MEMBER_ID else names.get(m, m)
                    for m in p.member_ids
                ),
                quote=False,
            )
            leader_raw = player_label if p.leader_id == USER_PARTY_MEMBER_ID else names.get(p.leader_id, p.leader_id)
            leader_attr = html.escape(" ".join(str(leader_raw).split()), quote=True)
            name_attr = html.escape(" ".join(str(p.name or kind_tag).split()), quote=True)
            goal_clean = " ".join(str(p.shared_goal).split()) if p.shared_goal else ""
            goal_str = f' goal="{html.escape(goal_clean, quote=True)}"' if goal_clean else ""
            p_lines.append(
                f'    <party name="{name_attr}" type="{kind_tag}" leader="{leader_attr}"{goal_str}>'
                f"{members_str}</party>"
            )
        blocks.append("  <active_parties>\n" + "\n".join(p_lines) + "\n  </active_parties>")

    # Track stay-turn excused departures first so <schedule_pressure> does not contradict them
    excused_departure_lines: list[str] = []
    departing_party_ids: set[str] = set()
    departing_solo_ids: set[str] = set()
    loc_names = location_names or {}

    if pre_turn.spatial_intent == "stay":
        for p in co_located_parties:
            if USER_PARTY_MEMBER_ID in p.member_ids:
                continue
            lcog = cogs.get(p.leader_id)
            lst = character_states.get(p.leader_id) if character_states else None
            if (
                lcog is None
                or lcog.skipped
                or getattr(lcog, "travel_intent", "default") != "excuse_self"
                or _is_character_excuse_suppressed_by_turn(
                    p.leader_id,
                    pre_turn=pre_turn,
                    choice_resolution=pre_turn.choice_resolutions.get(p.leader_id),
                    physical_stance=lst.physical_stance if lst is not None else None,
                )
            ):
                continue
            eligible, cue = is_unit_eligible_for_excused_departure(
                p.movement_plan,
                current_location_id=p.location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                valid_location_ids=set(loc_names.keys()) if loc_names else None,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            )
            if not eligible:
                continue
            departing_party_ids.add(p.id)
            dep_names: list[str] = [names.get(p.leader_id, p.leader_id)]
            stay_names: list[str] = []
            for mid in p.member_ids:
                if mid == p.leader_id:
                    continue
                mcog = cogs.get(mid)
                mst = character_states.get(mid) if character_states else None
                m_int = getattr(mcog, "travel_intent", "default") if (mcog and not mcog.skipped) else "default"
                if m_int == "stay_behind" or _is_character_excuse_suppressed_by_turn(
                    mid,
                    pre_turn=pre_turn,
                    choice_resolution=pre_turn.choice_resolutions.get(mid),
                    physical_stance=mst.physical_stance if mst is not None else None,
                ):
                    stay_names.append(names.get(mid, mid))
                else:
                    dep_names.append(names.get(mid, mid))
            if cue is None or cue.is_secret_target or not cue.target_location_id:
                dest_str = "an urgent engagement"
            else:
                loc_str = html.escape(loc_names.get(cue.target_location_id, cue.target_location_id), quote=False)
                safe_lbl = html.escape(cue.label, quote=False) if cue.label else None
                dest_str = f"{safe_lbl} at {loc_str}" if safe_lbl else loc_str
            stay_note = f" Remaining behind in {html.escape(active_location_name, quote=False)}: {', '.join(stay_names)}." if stay_names else ""
            excused_departure_lines.append(
                f"    - {', '.join(dep_names)} MUST excuse themselves and physically exit {html.escape(active_location_name, quote=False)} toward {dest_str}.{stay_note}"
            )

        if character_states:
            party_member_ids_pre = {m for p in active_parties for m in p.member_ids}
            for ch in present_characters:
                if ch.id in party_member_ids_pre:
                    continue
                cog = cogs.get(ch.id)
                st = character_states.get(ch.id)
                if (
                    cog is None
                    or cog.skipped
                    or getattr(cog, "travel_intent", "default") != "excuse_self"
                    or st is None
                    or st.current_location_id != active_location_id
                    or _is_character_excuse_suppressed_by_turn(
                        ch.id,
                        pre_turn=pre_turn,
                        choice_resolution=pre_turn.choice_resolutions.get(ch.id),
                        physical_stance=st.physical_stance,
                    )
                ):
                    continue
                eligible, cue = is_unit_eligible_for_excused_departure(
                    st.movement_plan,
                    current_location_id=st.current_location_id,
                    world_timestamp=world_timestamp,
                    world_edges=world_edges,
                    valid_location_ids=set(loc_names.keys()) if loc_names else None,
                    non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                )
                if not eligible:
                    continue
                departing_solo_ids.add(ch.id)
                if cue is None or cue.is_secret_target or not cue.target_location_id:
                    dest_str = "an urgent engagement"
                else:
                    loc_str = html.escape(loc_names.get(cue.target_location_id, cue.target_location_id), quote=False)
                    safe_lbl = html.escape(cue.label, quote=False) if cue.label else None
                    dest_str = f"{safe_lbl} at {loc_str}" if safe_lbl else loc_str
                excused_departure_lines.append(
                    f"    - {html.escape(ch.name, quote=False)} MUST excuse themselves and physically exit {html.escape(active_location_name, quote=False)} toward {dest_str}."
                )

    # 1.5 Derived Mode 2 upcoming reminders & schedule pressure (solo & NPC party, zero solo "party" wording)
    sched_lines: list[str] = []
    party_member_ids: set[str] = set()
    for p in active_parties:
        party_member_ids.update(p.member_ids)
    for p in co_located_parties:
        if USER_PARTY_MEMBER_ID in p.member_ids or p.id in departing_party_ids:
            continue
        p_cue = _format_routine_schedule_cue_line(
            p.movement_plan,
            current_location_id=p.location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            location_names=location_names,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            subject_prefix=f"Group '{p.name or 'Group'}' schedule:",
        )
        if p_cue:
            sched_lines.append(f"    - {p_cue}")
    if character_states:
        for ch in present_characters:
            if ch.id in party_member_ids or ch.id in departing_solo_ids:
                continue
            st = character_states.get(ch.id)
            if st is None or st.current_location_id != active_location_id:
                continue
            s_cue = _format_routine_schedule_cue_line(
                st.movement_plan,
                current_location_id=st.current_location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                location_names=location_names,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                subject_prefix=f"{ch.name}'s personal schedule:",
            )
            if s_cue:
                sched_lines.append(f"    - {s_cue}")
    if sched_lines:
        blocks.append(
            "  <schedule_pressure>\n"
            + "\n".join(sched_lines)
            + "\n    *(Reflect schedule urgency naturally in character reactions/tone without overriding current room presence unless resolved in dialogue.)*\n"
            "  </schedule_pressure>"
        )
    if excused_departure_lines:
        blocks.append(
            "  <excused_departure>\n"
            + "\n".join(excused_departure_lines)
            + "\n    CRITICAL: Depict each departing character/group excusing themselves in character and leaving the room by the end of the turn.\n"
            "  </excused_departure>"
        )

    # 2. Party Action directives for Phase 4 prose
    p_action = pre_turn.party_action
    if p_action is not None:
        if p_action.kind == "invite":
            out_lines: list[str] = []
            for tid in p_action.target_character_ids:
                cname = names.get(tid, tid)
                cog = cogs.get(tid)
                dec = (
                    "ACCEPT"
                    if cog is not None and not cog.skipped and cog.party_invite_decision == "accept"
                    else "REFUSE"
                )
                note = f" — Aim: {cog.want}" if cog and cog.want else ""
                out_lines.append(f"    - {cname}: {dec}{note}")
            if out_lines:
                blocks.append(
                    "  <party_invite_outcomes>\n"
                    + "\n".join(out_lines)
                    + "\n    CRITICAL: Prose MUST depict each invited character accepting or refusing strictly matching above.\n"
                    "  </party_invite_outcomes>"
                )
        elif p_action.kind == "leave":
            blocks.append(
                f'  <party_event type="leave">{player_label} left the party cleanly. '
                f'Depict remaining companions reacting naturally to parting ways.</party_event>'
            )
        elif p_action.kind == "kick":
            kicked = ", ".join(names.get(t, t) for t in p_action.target_character_ids)
            blocks.append(
                f'  <party_event type="kick">{player_label} removed {kicked} from the party. '
                "Depict the dismissal and immediate in-character reaction.</party_event>"
            )
        elif p_action.kind == "disband":
            blocks.append(
                f'  <party_event type="disband">{player_label} disbanded the party completely. '
                "Depict everyone reacting to the end of the group.</party_event>"
            )

    # 3. Conditional <movement_resolution> STRICTLY when pre_turn.spatial_intent != "stay"
    if pre_turn.spatial_intent != "stay" and present_characters:
        dest_label = pre_turn.target_location_hint or "the destination"
        moving_with: list[str] = []
        staying_behind: list[str] = []

        # Track whether an NPC-only party leader in the room chose follow_player
        npc_leader_following_player: dict[str, bool] = {}
        for p in co_located_parties:
            if USER_PARTY_MEMBER_ID in p.member_ids:
                continue
            lcog = cogs.get(p.leader_id)
            l_int = getattr(lcog, "travel_intent", "default") if (lcog and not lcog.skipped) else "default"
            npc_leader_following_player[p.id] = l_int == "follow_player"

        for ch in present_characters:
            party = find_member_party(active_parties, ch.id)
            cog = cogs.get(ch.id)
            intent = getattr(cog, "travel_intent", "default") if (cog and not cog.skipped) else "default"
            if party is not None and party.location_id == active_location_id:
                if USER_PARTY_MEMBER_ID in party.member_ids:
                    will_move = intent != "stay_behind"
                elif ch.id == party.leader_id:
                    will_move = intent == "follow_player"
                else:
                    will_move = intent == "follow_player" or (
                        npc_leader_following_player.get(party.id, False) and intent != "stay_behind"
                    )
            else:
                will_move = intent == "follow_player"

            if will_move:
                moving_with.append(ch.name)
            else:
                staying_behind.append(ch.name)

        move_str = ", ".join(moving_with) if moving_with else f"None ({player_label} travels alone)"
        stay_str = ", ".join(staying_behind) if staying_behind else "None"
        stay_rule = (
            f"Characters listed under Staying Behind MUST remain at {active_location_name} in your prose and MUST NOT arrive at {dest_label}."
            if staying_behind
            else "All present companions accompany the movement if it succeeds."
        )
        blocks.append(
            f'  <movement_resolution destination="{dest_label}" origin="{active_location_name}">\n'
            f"    If {player_label}'s movement succeeds:\n"
            f"    - Moving with {player_label}: {move_str}\n"
            f"    - Staying Behind in {active_location_name}: {stay_str}\n"
            f"    CRITICAL: {stay_rule}\n"
            "  </movement_resolution>"
        )

    if not blocks:
        return ""
    return "\n" + "\n".join(blocks)
