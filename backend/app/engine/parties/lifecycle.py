"""Core party queries, co-location strictness reconciliation, and membership lifecycle mutations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import random
from typing import Literal
import uuid

from app.engine.parties.intent_signals import (
    _is_character_excuse_suppressed_by_turn as _is_character_excuse_suppressed_by_turn,
    _segment_has_escort_signal as _segment_has_escort_signal,
    is_character_escorting_in_text as is_character_escorting_in_text,
    is_character_mentioned_word_bounded as is_character_mentioned_word_bounded,
    is_unit_eligible_for_excused_departure as is_unit_eligible_for_excused_departure,
    resolve_character_travel_intent_enum as resolve_character_travel_intent_enum,
)
from app.schemas.character import CognitionBlock
from app.schemas.party import (
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyInviteDecision,
    PartyInviteOutcome,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    pause_plan_in_party,
)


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
