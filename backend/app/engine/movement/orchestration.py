"""Batch off-screen unit movement advancement, excused departures, and in-transit queries."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from app.engine.movement.advancement import advance_movement_plan
from app.engine.movement.appointments import (
    AppointmentUnitMeta,
    reconcile_held_plan_appointments,
)
from app.engine.movement.plan_builder import reroute_movement_plan_after_relocation
from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.engine.movement.routines import evaluate_routine_schedule_state
from app.engine.movement.routing import (
    MIN_EFFECTIVE_LEG_MINUTES,
    _MovementUnit,
    compute_shortest_path,
)
from app.engine.world_clock import parse_world_timestamp
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.world import LocationEdge, LocationNode


def execute_excused_departure_step(
    *,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
    unit_name: str,
    party_id: str | None,
    character_id: str | None,
    current_location_id: str,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Deterministically execute smart catch-up and step off-scene when an overdue Mode 2 unit excuses itself."""
    if (
        plan.route_stops
        or plan.mode != "routine"
        or (not plan.routine_entries and not plan.appointments)
        or is_plan_paused_in_party(plan)
    ):
        return current_location_id, plan, []
    anchor_ts = prev_world_timestamp or new_world_timestamp
    if parse_world_timestamp(anchor_ts) is None:
        return current_location_id, plan, []

    eff_elapsed = max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)
    base_plan = plan.model_copy(
        update={
            "status": "dwelling" if plan.status == "paused_on_scene" else plan.status,
            "status_reason": None,
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
        }
    )
    anchor_cue = evaluate_routine_schedule_state(
        base_plan,
        current_location_id=current_location_id,
        world_timestamp=anchor_ts,
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    initial_first_hop: str | None = None
    if anchor_cue.target_location_id and anchor_cue.target_location_id != current_location_id:
        initial_path_res = compute_shortest_path(
            current_location_id,
            anchor_cue.target_location_id,
            edges,
            known_secret_links=base_plan.known_secret_links,
            bypass_blocked_links=base_plan.bypass_blocked_links,
            unit_speed_modifier=base_plan.unit_speed_modifier,
        )
        if initial_path_res and len(initial_path_res[0]) >= 2:
            initial_first_hop = initial_path_res[0][1]

    stepped_loc, stepped_plan, sub_events = advance_routine_movement_plan(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        current_location_id=current_location_id,
        plan=base_plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=eff_elapsed,
        start_player_location_id=None,
        new_player_location_id=player_location_id,
        prev_world_timestamp=anchor_ts,
        new_world_timestamp=new_world_timestamp or anchor_ts,
        co_located_hold=False,
        allow_initial_co_located_departure=True,
    )
    if stepped_plan is None:
        return stepped_loc, None, sub_events
    if stepped_loc == current_location_id and not stepped_plan.in_transit:
        return stepped_loc, stepped_plan, sub_events

    still_at_origin_in_transit = (
        stepped_plan.in_transit
        and stepped_loc == current_location_id
        and len(stepped_plan.waypoints) >= 2
        and stepped_plan.waypoints[0] == current_location_id
    )
    first_hop = initial_first_hop or (
        stepped_plan.waypoints[1]
        if still_at_origin_in_transit
        else next(
            (ev.to_location_id for ev in sub_events if ev.to_location_id and ev.to_location_id != current_location_id),
            stepped_loc,
        )
    )
    next_wp = stepped_plan.waypoints[1] if still_at_origin_in_transit else None
    ratio = (
        next((ev.progress_ratio for ev in sub_events if ev.progress_ratio is not None), None)
        if still_at_origin_in_transit
        else None
    )
    if first_hop and first_hop != current_location_id:
        hop_label = location_names.get(first_hop, first_hop)
        note = f"{unit_name} excused themselves and headed toward {hop_label}."
    else:
        note = f"{unit_name} excused themselves and left."

    departure_ev = MovementEvent(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        kind="excused_departure",
        from_location_id=current_location_id,
        to_location_id=first_hop or stepped_loc,
        next_waypoint_id=next_wp,
        progress_ratio=ratio,
        note=note,
    )
    filtered_sub = [ev for ev in sub_events if ev.kind not in ("in_transit", "moved")]
    return stepped_loc, stepped_plan, [departure_ev, *filtered_sub]


def execute_route_departure_step(
    *,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
    unit_name: str,
    party_id: str | None,
    character_id: str | None,
    current_location_id: str,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Deterministically execute an armed Mode 1 Route departure onto its outgoing edge."""
    if (
        not plan.route_stops
        or not plan.depart_next_turn
        or is_plan_paused_in_party(plan)
        or plan.in_transit
        or plan.dwell_remaining_minutes > 1e-9
        or plan.status in ("arrived", "blocked")
    ):
        return current_location_id, plan, []
    targets = list(plan.target_location_ids)
    if not targets:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    idx = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    goal = targets[idx]
    if goal not in valid_location_ids or goal == current_location_id:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    initial_path_res = compute_shortest_path(
        current_location_id,
        goal,
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if initial_path_res is None or len(initial_path_res[0]) < 2:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    initial_first_hop = initial_path_res[0][1]

    eff_elapsed = max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)
    base_plan = plan.model_copy(
        update={
            "status": "moving",
            "depart_next_turn": False,
            "status_reason": None,
        }
    )
    stepped_loc, stepped_plan, sub_events = advance_movement_plan(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        current_location_id=current_location_id,
        plan=base_plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=eff_elapsed,
        start_player_location_id=None,
        new_player_location_id=player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        co_located_hold=False,
        allow_initial_co_located_departure=True,
    )
    if stepped_loc == current_location_id and not (
        stepped_plan is not None and stepped_plan.in_transit
    ):
        return stepped_loc, stepped_plan, sub_events

    still_at_origin_in_transit = bool(
        stepped_plan is not None
        and stepped_plan.in_transit
        and stepped_loc == current_location_id
        and len(stepped_plan.waypoints) >= 2
        and stepped_plan.waypoints[0] == current_location_id
    )
    first_hop = initial_first_hop or (
        stepped_plan.waypoints[1]
        if (still_at_origin_in_transit and stepped_plan is not None)
        else next(
            (ev.to_location_id for ev in sub_events if ev.to_location_id and ev.to_location_id != current_location_id),
            stepped_loc,
        )
    )
    next_wp = (
        stepped_plan.waypoints[1]
        if (still_at_origin_in_transit and stepped_plan is not None)
        else None
    )
    ratio = (
        next((ev.progress_ratio for ev in sub_events if ev.progress_ratio is not None), None)
        if still_at_origin_in_transit
        else None
    )
    if first_hop and first_hop != current_location_id:
        hop_label = location_names.get(first_hop, first_hop)
        note = f"{unit_name} departed toward {hop_label}."
    else:
        note = f"{unit_name} departed."

    departure_ev = MovementEvent(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        kind="route_departure",
        from_location_id=current_location_id,
        to_location_id=first_hop or stepped_loc,
        next_waypoint_id=next_wp,
        progress_ratio=ratio,
        note=note,
    )
    filtered_sub = [ev for ev in sub_events if ev.kind not in ("in_transit", "moved")]
    return stepped_loc, stepped_plan, [departure_ev, *filtered_sub]


def _unpause_plan_after_player_exit(
    plan: MovementPlan | None,
    unit_location_id: str,
    *,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
    new_world_timestamp: str | None,
) -> MovementPlan | None:
    if (
        plan is None
        or plan.status != "paused_on_scene"
        or new_player_location_id is None
        or unit_location_id == new_player_location_id
    ):
        return plan
    if plan.mode == "routine" and not plan.route_stops:
        return reroute_movement_plan_after_relocation(
            plan,
            unit_location_id,
            edges,
            valid_location_ids=valid_location_ids,
            player_location_id=new_player_location_id,
            world_timestamp=new_world_timestamp,
        )
    if plan.route_stops:
        if plan.dwell_remaining_minutes > 1e-9:
            return plan.model_copy(update={"status": "dwelling", "depart_next_turn": False})
        cur_goal = (
            plan.target_location_ids[plan.target_index]
            if 0 <= plan.target_index < len(plan.target_location_ids)
            else None
        )
        if edges and (len(plan.waypoints) < 2 or unit_location_id == cur_goal):
            return reroute_movement_plan_after_relocation(
                plan,
                unit_location_id,
                edges,
                valid_location_ids=valid_location_ids,
                player_location_id=new_player_location_id,
                world_timestamp=new_world_timestamp,
            )
        return plan.model_copy(update={"status": "moving", "depart_next_turn": False})
    return plan


def get_in_transit_character_ids(
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot] | None = None,
) -> set[str]:
    """Return IDs of all characters currently mid-edge (`in_transit=True`)."""
    in_transit_ids: set[str] = set()
    for p in parties:
        if p.movement_plan is not None and p.movement_plan.in_transit:
            for mid in p.member_ids:
                if mid != USER_PARTY_MEMBER_ID:
                    in_transit_ids.add(mid)
    for cid, st in (character_states or {}).items():
        if (
            st.movement_plan is not None
            and st.movement_plan.in_transit
            and not is_plan_paused_in_party(st.movement_plan)
        ):
            in_transit_ids.add(cid)
    return in_transit_ids


def _resolve_unit_skip_or_hold(
    plan: MovementPlan,
    location_id: str,
    *,
    is_skipped: bool,
    in_delay_set: bool,
    new_player_location_id: str | None,
) -> tuple[bool, bool]:
    """Return (should_skip_entirely, is_delay_hold) for a party or solo unit."""
    is_delay_hold = (
        plan.mode == "routine"
        and (
            in_delay_set
            or (
                is_skipped
                and not plan.in_transit
                and new_player_location_id is not None
                and location_id == new_player_location_id
            )
        )
    )
    return (is_skipped and not is_delay_hold), is_delay_hold


def _advance_party_units(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_p_set: set[str],
    delay_p_set: set[str],
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    moved_char_locations: dict[str, str],
    all_events: list[MovementEvent],
) -> list[PartyRecord]:
    updated_parties: list[PartyRecord] = []
    for p in parties:
        if USER_PARTY_MEMBER_ID in p.member_ids or p.movement_plan is None:
            updated_parties.append(p)
            continue
        skip_now, is_delay_hold = _resolve_unit_skip_or_hold(
            p.movement_plan,
            p.location_id,
            is_skipped=p.id in skip_p_set,
            in_delay_set=p.id in delay_p_set,
            new_player_location_id=new_player_location_id,
        )
        if skip_now:
            eff_p_plan: MovementPlan | None = p.movement_plan
            if eff_p_plan.appointments and new_world_timestamp:
                eff_p_plan, appt_evs = reconcile_held_plan_appointments(
                    eff_p_plan,
                    current_location_id=p.location_id,
                    world_timestamp=new_world_timestamp,
                    meta=AppointmentUnitMeta("party", p.id, p.name or "NPC Group", p.id, None),
                    location_names=location_names,
                    valid_location_ids=valid_location_ids,
                )
                all_events.extend(appt_evs)
            eff_p_plan = _unpause_plan_after_player_exit(
                eff_p_plan,
                p.location_id,
                edges=edges,
                valid_location_ids=valid_location_ids,
                new_player_location_id=new_player_location_id,
                new_world_timestamp=new_world_timestamp,
            )
            updated_parties.append(p.model_copy(update={"movement_plan": eff_p_plan}))
            continue
        unit = _MovementUnit(
            unit_kind="party",
            unit_id=p.id,
            unit_name=p.name or "NPC Group",
            party_id=p.id,
            character_id=None,
            current_location_id=p.location_id,
            plan=p.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
        )
        updated_parties.append(
            p.model_copy(update={"location_id": new_loc, "movement_plan": new_plan})
        )
        all_events.extend(evs)
        for mid in p.member_ids:
            if new_loc != p.location_id:
                moved_char_locations[mid] = new_loc
            else:
                prev_st = character_states.get(mid)
                if prev_st is not None and prev_st.current_location_id != new_loc:
                    moved_char_locations[mid] = new_loc
    return updated_parties


def _advance_solo_units(
    *,
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    npc_party_member_ids: set[str],
    player_party_member_ids: set[str],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_c_set: set[str],
    delay_c_set: set[str],
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    updated_char_plans: dict[str, MovementPlan | None],
    moved_char_locations: dict[str, str],
    all_events: list[MovementEvent],
) -> None:
    for cid, snap in character_states.items():
        if cid in npc_party_member_ids or cid in player_party_member_ids:
            continue
        if snap.movement_plan is None or is_plan_paused_in_party(snap.movement_plan):
            continue
        skip_now, is_delay_hold = _resolve_unit_skip_or_hold(
            snap.movement_plan,
            snap.current_location_id,
            is_skipped=cid in skip_c_set,
            in_delay_set=cid in delay_c_set,
            new_player_location_id=new_player_location_id,
        )
        if skip_now:
            eff_s_plan: MovementPlan | None = snap.movement_plan
            if eff_s_plan.appointments and new_world_timestamp:
                eff_s_plan, appt_evs = reconcile_held_plan_appointments(
                    eff_s_plan,
                    current_location_id=snap.current_location_id,
                    world_timestamp=new_world_timestamp,
                    meta=AppointmentUnitMeta(
                        "solo", cid, character_names.get(cid, cid), None, cid
                    ),
                    location_names=location_names,
                    valid_location_ids=valid_location_ids,
                )
                all_events.extend(appt_evs)
            eff_s_plan = _unpause_plan_after_player_exit(
                eff_s_plan,
                snap.current_location_id,
                edges=edges,
                valid_location_ids=valid_location_ids,
                new_player_location_id=new_player_location_id,
                new_world_timestamp=new_world_timestamp,
            )
            if eff_s_plan != snap.movement_plan:
                updated_char_plans[cid] = eff_s_plan
            continue
        unit = _MovementUnit(
            unit_kind="solo",
            unit_id=cid,
            unit_name=character_names.get(cid, cid),
            party_id=None,
            character_id=cid,
            current_location_id=snap.current_location_id,
            plan=snap.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
        )
        if new_plan != snap.movement_plan:
            updated_char_plans[cid] = new_plan
        if new_loc != snap.current_location_id:
            moved_char_locations[cid] = new_loc
        all_events.extend(evs)


def advance_all_offscreen_movements(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    locations: Sequence[LocationNode],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_party_ids: Sequence[str] | set[str] = (),
    skip_character_ids: Sequence[str] | set[str] = (),
    prev_world_timestamp: str | None = None,
    new_world_timestamp: str | None = None,
    delay_check_party_ids: Sequence[str] | set[str] = (),
    delay_check_character_ids: Sequence[str] | set[str] = (),
) -> tuple[
    list[PartyRecord],
    dict[str, MovementPlan | None],
    dict[str, str],
    list[MovementEvent],
]:
    """Advance all off-screen NPC parties and solo NPCs in a unified pass (plus Mode 2 co-located holds)."""
    valid_location_ids = {loc.id for loc in locations}
    location_names = {loc.id: loc.name for loc in locations}
    npc_party_member_ids: set[str] = set()
    player_party_member_ids: set[str] = set()
    for p in parties:
        if USER_PARTY_MEMBER_ID in p.member_ids:
            player_party_member_ids.update(m for m in p.member_ids if m != USER_PARTY_MEMBER_ID)
        else:
            npc_party_member_ids.update(p.member_ids)

    updated_char_plans: dict[str, MovementPlan | None] = {}
    moved_char_locations: dict[str, str] = {}
    all_events: list[MovementEvent] = []

    updated_parties = _advance_party_units(
        parties=parties,
        character_states=character_states,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        elapsed_minutes=elapsed_minutes,
        skip_p_set=set(skip_party_ids),
        delay_p_set=set(delay_check_party_ids),
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        moved_char_locations=moved_char_locations,
        all_events=all_events,
    )

    # Preserve and pause personal schedules while members belong to any party (never wipe).
    for mid_set, pause_status in (
        (npc_party_member_ids, "paused_in_npc_party"),
        (player_party_member_ids, "paused_in_player_party"),
    ):
        for mid in mid_set:
            prev_st = character_states.get(mid)
            if prev_st is None or prev_st.movement_plan is None:
                continue
            paused: MovementPlan | None = pause_plan_in_party(
                prev_st.movement_plan,
                pause_status,  # type: ignore[arg-type]
            )
            if paused is not None and paused.appointments and new_world_timestamp:
                live_loc = moved_char_locations.get(mid, prev_st.current_location_id)
                paused, appt_evs = reconcile_held_plan_appointments(
                    paused,
                    current_location_id=live_loc,
                    world_timestamp=new_world_timestamp,
                    meta=AppointmentUnitMeta(
                        "solo", mid, character_names.get(mid, mid), None, mid
                    ),
                    location_names=location_names,
                    valid_location_ids=valid_location_ids,
                )
                all_events.extend(appt_evs)
            if paused != prev_st.movement_plan:
                updated_char_plans[mid] = paused

    _advance_solo_units(
        character_states=character_states,
        character_names=character_names,
        npc_party_member_ids=npc_party_member_ids,
        player_party_member_ids=player_party_member_ids,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        elapsed_minutes=elapsed_minutes,
        skip_c_set=set(skip_character_ids),
        delay_c_set=set(delay_check_character_ids),
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        updated_char_plans=updated_char_plans,
        moved_char_locations=moved_char_locations,
        all_events=all_events,
    )

    return updated_parties, updated_char_plans, moved_char_locations, all_events
