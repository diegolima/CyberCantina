"""Spoiler-gated movement inspection, proposal player-masking, and unmasked leaf loading."""

from __future__ import annotations

from typing import Any

from app.db.repos.fog_of_war import resolve_pov_discovered_state_for_turn
from app.db.repository import CantinaRepository
from app.engine.gm_talk import _BranchVisibility, is_party_visible_to_gm, visible_party_member_ids
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    evaluate_routine_schedule_state,
    is_world_clock_parseable,
    mask_movement_plan_for_player,
)
from app.engine.parties import default_party_name, find_member_party
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.gm import GmMovementProposal, GmSourceRef
from app.schemas.party import MovementPlan, SECRET_ROUTINE_LOCATION_SENTINEL
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LocationEdge, LocationNode, resolve_revealed_edge_pairs


def _load_unmasked_world_and_leaf(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
) -> tuple[list[LocationNode], list[LocationEdge], str, Any, dict[str, Any], set[str]]:
    """Load full active-branch world & unmasked leaf snapshot so GM tools never inspect pre-masked state."""
    try:
        world_rec = repo.get_world(
            bundle.campaign.world_id,
            owner_id=bundle.campaign.owner_id,
            valid_turn_ids=vis.valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locations = list(world_rec.locations)
        world_edges = list(world_rec.edges)
    except Exception:
        full_locations = list(bundle.visible_locations)
        world_edges = list(bundle.visible_edges)

    raw_leaf = None
    leaf_id = bundle.campaign.active_leaf_turn_id
    if leaf_id:
        try:
            raw_leaf = repo.get_turn_node(leaf_id)
        except Exception:
            raw_leaf = None

    raw_snap = raw_leaf.world_snapshot if raw_leaf is not None else bundle.current_world_snapshot
    raw_states = (
        raw_leaf.character_states
        if raw_leaf is not None and raw_leaf.character_states
        else bundle.character_states
    )
    anchor_loc_id = raw_snap.active_location_id or bundle.active_location.id
    if vis.unlock_lore:
        reachable_ids = {loc.id for loc in full_locations}
    else:
        if raw_leaf is not None:
            _, pov_disc, _ = resolve_pov_discovered_state_for_turn(bundle.campaign, raw_leaf)
            rev_ids = set(pov_disc.revealed_edge_ids or ())
            visited_loc_ids = list(pov_disc.visited_location_ids or ())
            raw_snap = raw_snap.model_copy(
                update={
                    "revealed_edge_ids": list(pov_disc.revealed_edge_ids),
                    "visited_location_ids": visited_loc_ids,
                    "visited_container_ids": list(pov_disc.visited_container_ids),
                    "revealed_lore_ids": list(pov_disc.revealed_lore_ids),
                    "revealed_prop_ids": list(pov_disc.revealed_prop_ids),
                    "met_character_ids": list(pov_disc.met_character_ids),
                }
            )
        else:
            rev_ids = set(raw_snap.revealed_edge_ids or ())
            visited_loc_ids = list(raw_snap.visited_location_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
        start_id = next(
            (loc.id for loc in full_locations if loc.is_starting_location),
            full_locations[0].id if full_locations else anchor_loc_id,
        )
        reachable_ids = compute_non_secret_reachable_location_ids(
            full_locations,
            world_edges,
            start_location_id=start_id,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            visited_location_ids=visited_loc_ids,
            current_location_id=anchor_loc_id,
        )
    return full_locations, world_edges, anchor_loc_id, raw_snap, dict(raw_states), reachable_ids


def _plan_has_secret_stops(
    plan: MovementPlan | None,
    *,
    non_secret_reachable_ids: set[str],
) -> bool:
    if plan is None:
        return False
    for entry in plan.routine_entries:
        if entry.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or entry.location_id not in non_secret_reachable_ids:
            return True
    for appt in plan.appointments:
        if appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or appt.location_id not in non_secret_reachable_ids:
            return True
    for stop in plan.route_stops:
        if stop.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or stop.location_id not in non_secret_reachable_ids:
            return True
    for tid in plan.target_location_ids:
        if tid not in non_secret_reachable_ids:
            return True
    for ov in plan.known_secret_links:
        if (
            ov.from_location_id not in non_secret_reachable_ids
            or ov.to_location_id not in non_secret_reachable_ids
        ):
            return True
    return False


def mask_gm_movement_proposals_for_player(
    proposals: list[GmMovementProposal],
    *,
    unlock_lore: bool,
    edges: list[LocationEdge],
    revealed_edge_ids: set[str],
    revealed_edge_pairs: set[tuple[str, str]],
    non_secret_reachable_ids: set[str],
) -> list[GmMovementProposal]:
    """Redact secret stops & rationale in persisted GmMovementProposal cards when GM Mode is OFF."""
    _unused = (edges, revealed_edge_ids, revealed_edge_pairs)
    if unlock_lore or not proposals:
        return list(proposals)
    masked_list: list[GmMovementProposal] = []
    for prop in proposals:
        d = prop.draft
        has_secret_entry = any(
            e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or e.location_id not in non_secret_reachable_ids
            for e in d.routine_entries
        )
        has_secret_appointment = any(
            a.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or a.location_id not in non_secret_reachable_ids
            for a in d.appointments
        )
        has_secret_route_stop = any(
            s.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or s.location_id not in non_secret_reachable_ids
            for s in d.route_stops
        )
        has_secret_target = any(
            tid == SECRET_ROUTINE_LOCATION_SENTINEL
            or tid not in non_secret_reachable_ids
            for tid in d.target_location_ids
        )
        has_secret = bool(
            prop.has_hidden_secret_stops
            or has_secret_entry
            or has_secret_appointment
            or has_secret_route_stop
            or has_secret_target
        )
        if not has_secret:
            masked_list.append(prop)
            continue
        if d.action == "clear":
            masked_draft = d.model_copy(
                update={
                    "routine_entries": [],
                    "appointments": [],
                    "route_stops": [],
                    "target_location_ids": [],
                    "depart_next_turn": False,
                    "rationale": "",
                }
            )
        else:
            masked_entries = [
                e.model_copy(update={"location_id": SECRET_ROUTINE_LOCATION_SENTINEL, "label": None})
                if (
                    e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
                    or e.location_id not in non_secret_reachable_ids
                )
                else e
                for e in d.routine_entries
            ]
            masked_appts = [
                a.model_copy(
                    update={
                        "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                        "label": None,
                        "meeting_with": [],
                        "meeting_with_hidden": True,
                    }
                )
                if (
                    a.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
                    or a.location_id not in non_secret_reachable_ids
                )
                else a
                for a in d.appointments
            ]
            masked_stops = [
                s.model_copy(update={"location_id": SECRET_ROUTINE_LOCATION_SENTINEL, "label": None})
                if (
                    s.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
                    or s.location_id not in non_secret_reachable_ids
                )
                else s
                for s in d.route_stops
            ]
            filtered_targets = [
                tid
                for tid in d.target_location_ids
                if tid != SECRET_ROUTINE_LOCATION_SENTINEL and tid in non_secret_reachable_ids
            ]
            masked_draft = d.model_copy(
                update={
                    "routine_entries": masked_entries,
                    "appointments": masked_appts,
                    "route_stops": masked_stops,
                    "target_location_ids": filtered_targets,
                    "depart_next_turn": False if d.action == "clear_route" else d.depart_next_turn,
                    "rationale": "",
                }
            )
        masked_list.append(
            prop.model_copy(update={"draft": masked_draft, "has_hidden_secret_stops": True})
        )
    return masked_list


def _format_live_routine_state(
    plan: MovementPlan | None,
    cur_loc: str,
    *,
    world_ts: str | None,
    world_edges: list[LocationEdge],
    valid_location_ids: set[str],
    non_secret_reachable_ids: set[str] | None,
) -> dict[str, Any] | None:
    if plan is None or plan.mode != "routine" or not (plan.routine_entries or plan.appointments):
        return None
    cue = evaluate_routine_schedule_state(
        plan,
        current_location_id=cur_loc,
        world_timestamp=world_ts,
        edges=world_edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_ids=non_secret_reachable_ids,
    )
    return {
        "cue_kind": cue.cue_kind,
        "target_time": cue.target_time,
        "target_location_id": cue.target_location_id,
        "label": cue.label,
        "scheduled_departure_at": cue.scheduled_departure_at,
        "late_by_minutes": cue.late_by_minutes,
        "approaching_minutes": cue.approaching_minutes,
        "is_at_target_room": cue.is_at_target_room,
        "is_secret_target": cue.is_secret_target,
        "is_appointment": cue.is_appointment,
        "active_appointment_id": cue.appointment_id,
        "blocked_reason": cue.blocked_reason,
    }


def _serialize_visible_npc_party(
    party: Any,
    *,
    vis: _BranchVisibility,
    char_records: dict[str, Any],
    unit_query: str,
    reachable_ids: set[str],
    world_edges: list[LocationEdge],
    rev_ids: set[str],
    rev_pairs: set[tuple[str, str]],
    loc_names: dict[str, str],
    world_ts: str | None,
    valid_loc_ids: set[str],
    ns_ids: set[str] | None,
) -> tuple[dict[str, Any], GmSourceRef] | None:
    vis_member_ids = visible_party_member_ids(party, vis)
    p_name = party.name or default_party_name(
        vis_member_ids, {cid: c.name for cid, c in char_records.items()}
    )
    member_names = [char_records[m].name if m in char_records else m for m in vis_member_ids]
    if unit_query and (
        unit_query not in party.id.lower()
        and unit_query not in p_name.lower()
        and not any(unit_query in mn.lower() for mn in member_names)
    ):
        return None
    loc_hidden = not vis.unlock_lore and party.location_id not in reachable_ids
    masked_mp = (
        party.movement_plan
        if (party.movement_plan is None or vis.unlock_lore)
        else mask_movement_plan_for_player(
            party.movement_plan,
            edges=world_edges,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            non_secret_reachable_ids=reachable_ids,
        )
    )
    eff_leader_id = (
        party.leader_id
        if party.leader_id in vis_member_ids
        else (vis_member_ids[0] if vis_member_ids else party.leader_id)
    )
    entry = {
        "party_id": party.id,
        "name": p_name,
        "leader_id": eff_leader_id,
        "member_ids": list(vis_member_ids),
        "member_names": member_names,
        "location_id": SECRET_ROUTINE_LOCATION_SENTINEL if loc_hidden else party.location_id,
        "location_name": (
            "Unknown location" if loc_hidden else loc_names.get(party.location_id, party.location_id)
        ),
        "shared_goal": party.shared_goal,
        "movement_plan": masked_mp.model_dump() if masked_mp is not None else None,
        "routine_state": _format_live_routine_state(
            party.movement_plan,
            party.location_id,
            world_ts=world_ts,
            world_edges=world_edges,
            valid_location_ids=valid_loc_ids,
            non_secret_reachable_ids=ns_ids,
        ),
    }
    return entry, GmSourceRef(kind="character", id=eff_leader_id, label=p_name)


def _tool_get_movement_plans(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
) -> tuple[dict[str, Any], list[GmSourceRef], GmMovementProposal | None]:
    sources: list[GmSourceRef] = []
    unit_query = str(args.get("unit_query") or "").strip().lower()
    include_locs = args.get("include_routable_locations", True) is not False
    full_locs, world_edges, active_loc_id, raw_snap, raw_states, reachable_ids = (
        _load_unmasked_world_and_leaf(repo, bundle=bundle, vis=vis)
    )
    valid_loc_ids = {loc.id for loc in full_locs}
    loc_names = {loc.id: loc.name for loc in full_locs}
    world_ts = raw_snap.world_timestamp
    clock_parseable = is_world_clock_parseable(world_ts)
    rev_ids = set(raw_snap.revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
    raw_parties = list(raw_snap.parties or [])
    npc_parties = [
        p
        for p in raw_parties
        if not party_contains_controlled_actor(
            p.member_ids,
            persona_character_id=vis.persona_character_id,
            active_pov_actor_id=vis.pov_actor_id,
        )
        and is_party_visible_to_gm(p, vis)
    ]
    char_records = {
        cid: c
        for cid, c in bundle.character_records.items()
        if cid in vis.visible_character_ids
    }
    ns_ids = None if vis.unlock_lore else reachable_ids

    parties_out: list[dict[str, Any]] = []
    for party in npc_parties:
        serialized = _serialize_visible_npc_party(
            party,
            vis=vis,
            char_records=char_records,
            unit_query=unit_query,
            reachable_ids=reachable_ids,
            world_edges=world_edges,
            rev_ids=rev_ids,
            rev_pairs=rev_pairs,
            loc_names=loc_names,
            world_ts=world_ts,
            valid_loc_ids=valid_loc_ids,
            ns_ids=ns_ids,
        )
        if serialized is not None:
            p_entry, src_ref = serialized
            parties_out.append(p_entry)
            sources.append(src_ref)

    solos_out: list[dict[str, Any]] = []
    for cid, char in char_records.items():
        c_party = find_member_party(raw_parties, cid)
        st = raw_states.get(cid)
        raw_mp = st.movement_plan if st is not None else None
        in_npc_party = bool(
            c_party is not None
            and not party_contains_controlled_actor(
                c_party.member_ids,
                persona_character_id=vis.persona_character_id,
                active_pov_actor_id=vis.pov_actor_id,
            )
        )
        if in_npc_party and raw_mp is None:
            continue
        if unit_query and unit_query not in cid.lower() and unit_query not in char.name.lower():
            continue
        cur_loc = st.current_location_id if st is not None else active_loc_id
        loc_hidden = not vis.unlock_lore and cur_loc not in reachable_ids
        masked_mp = (
            raw_mp
            if (raw_mp is None or vis.unlock_lore)
            else mask_movement_plan_for_player(
                raw_mp,
                edges=world_edges,
                revealed_edge_ids=rev_ids,
                revealed_edge_pairs=rev_pairs,
                non_secret_reachable_ids=reachable_ids,
            )
        )
        solos_out.append(
            {
                "character_id": cid,
                "name": char.name,
                "in_player_party": bool(
                    c_party is not None
                    and party_contains_controlled_actor(
                        c_party.member_ids,
                        persona_character_id=vis.persona_character_id,
                        active_pov_actor_id=vis.pov_actor_id,
                    )
                ),
                "in_npc_party": in_npc_party,
                "paused_in_party": c_party is not None,
                "party_id": c_party.id if c_party is not None else None,
                "party_name": (c_party.name or c_party.id) if c_party is not None else None,
                "location_id": SECRET_ROUTINE_LOCATION_SENTINEL if loc_hidden else cur_loc,
                "location_name": "Unknown location" if loc_hidden else loc_names.get(cur_loc, cur_loc),
                "movement_plan": masked_mp.model_dump() if masked_mp is not None else None,
                "routine_state": _format_live_routine_state(
                    raw_mp,
                    cur_loc,
                    world_ts=world_ts,
                    world_edges=world_edges,
                    valid_location_ids=valid_loc_ids,
                    non_secret_reachable_ids=ns_ids,
                ),
            }
        )
        sources.append(GmSourceRef(kind="character", id=cid, label=char.name))

    routable_locs = (
        [{"id": loc.id, "name": loc.name} for loc in full_locs if vis.unlock_lore or loc.id in reachable_ids]
        if include_locs
        else []
    )
    return (
        {
            "world_timestamp": world_ts,
            "clock_parseable": clock_parseable,
            "clock_note": (
                "Clock is parseable; both Mode 2 ('routine') and Mode 1 ('manual') plans are supported."
                if clock_parseable
                else "Custom/unparseable calendar; ONLY Mode 1 ('manual') plans are allowed."
            ),
            "active_location_id": active_loc_id,
            "unlock_lore": vis.unlock_lore,
            "parties": parties_out,
            "solo_characters": solos_out,
            "routable_locations": routable_locs,
        },
        sources,
        None,
    )
