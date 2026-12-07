"""NPC party creation/disbanding and campaign movement plan mutations."""

from __future__ import annotations

import json
from typing import Any

from app.db.repos.base import ForbiddenMovementPlanError, _dump_movement_plan_json
from app.engine.movement import (
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
    is_world_clock_parseable,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties import apply_party_disband, create_npc_only_party, find_member_party
from app.schemas.party import (
    AppointmentEntry,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    _collapse_consecutive_route_stops,
    _sort_and_validate_appointments,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import WorldRecord


class CampaignPartiesMixin:
    """NPC-only party lifecycle and validated party/character movement-plan mutations."""

    def _resolve_player_reachable_ids(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
    ) -> set[str]:
        start_loc_id = next(
            (loc.id for loc in world.locations if loc.is_starting_location),
            world.locations[0].id if world.locations else leaf_turn.world_snapshot.active_location_id,
        )
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            world.id,
            leaf_turn.world_snapshot.revealed_edge_ids,
        )
        return compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=leaf_turn.world_snapshot.visited_location_ids or (),
            current_location_id=leaf_turn.world_snapshot.active_location_id,
        )

    def _merge_movement_plan_inputs(
        self,
        *,
        existing_plan: MovementPlan | None,
        clear_route: bool,
        clear_routine: bool,
        clear_appointments: bool,
        mode: MovementPlanMode | None,
        target_location_ids: list[str] | None,
        route_stops: list[RouteStop] | None,
        routine_entries: list[RoutineEntry] | None,
        appointments: list[AppointmentEntry] | None,
        loop: bool | None,
        dwell_minutes: int | None,
        unit_speed_modifier: float | None,
        known_secret_links: list[MovementLinkOverride] | None,
        bypass_blocked_links: list[MovementLinkOverride] | None,
    ) -> tuple[
        list[RouteStop],
        list[RoutineEntry],
        list[AppointmentEntry],
        bool,
        int,
        float,
        list[MovementLinkOverride],
        list[MovementLinkOverride],
        bool,
    ]:
        eff_dwell = dwell_minutes if dwell_minutes is not None else (existing_plan.dwell_minutes if existing_plan else 0)
        eff_speed = unit_speed_modifier if unit_speed_modifier is not None else (existing_plan.unit_speed_modifier if existing_plan else 1.0)
        eff_loop = loop if loop is not None else (existing_plan.loop if existing_plan else False)
        k_links = list(known_secret_links) if known_secret_links is not None else (list(existing_plan.known_secret_links) if existing_plan else [])
        b_links = list(bypass_blocked_links) if bypass_blocked_links is not None else (list(existing_plan.bypass_blocked_links) if existing_plan else [])

        if clear_route:
            eff_stops: list[RouteStop] = []
        elif route_stops is not None:
            parsed_stops = [
                s if isinstance(s, RouteStop) else RouteStop.model_validate(s)
                for s in route_stops
            ]
            eff_stops = _collapse_consecutive_route_stops(parsed_stops)
        elif target_location_ids is not None:
            collapsed: list[str] = []
            for raw in target_location_ids:
                cid = str(raw or "").strip()
                if cid and (not collapsed or collapsed[-1] != cid):
                    collapsed.append(cid)
            eff_stops = [
                RouteStop(location_id=tid, linger_minutes=eff_dwell)
                for tid in collapsed
            ]
        else:
            eff_stops = list(existing_plan.route_stops) if existing_plan else []

        if clear_routine:
            eff_routine: list[RoutineEntry] = []
        elif routine_entries is not None:
            eff_routine = [
                e if isinstance(e, RoutineEntry) else RoutineEntry.model_validate(e)
                for e in routine_entries
            ]
        else:
            eff_routine = list(existing_plan.routine_entries) if existing_plan else []

        if clear_appointments:
            eff_appointments: list[AppointmentEntry] = []
        elif appointments is not None:
            eff_appointments = [
                a if isinstance(a, AppointmentEntry) else AppointmentEntry.model_validate(a)
                for a in appointments
            ]
        else:
            eff_appointments = list(existing_plan.appointments) if existing_plan else []

        explicit_empty_clear = bool(
            clear_route
            or clear_routine
            or clear_appointments
            or (route_stops is not None and len(route_stops) == 0)
            or (routine_entries is not None and len(routine_entries) == 0)
            or (appointments is not None and len(appointments) == 0)
        )
        return (
            eff_stops,
            eff_routine,
            eff_appointments,
            eff_loop,
            eff_dwell,
            eff_speed,
            k_links,
            b_links,
            explicit_empty_clear,
        )

    def _validate_appointments_and_preserve_secrets(
        self,
        *,
        world: WorldRecord,
        valid_ids: set[str],
        reachable: set[str] | None,
        unlock_lore: bool,
        world_ts: str | None,
        existing_plan: MovementPlan | None,
        incoming_appointments: list[AppointmentEntry] | None,
        eff_appointments: list[AppointmentEntry],
    ) -> list[AppointmentEntry]:
        if not unlock_lore and reachable is not None:
            if incoming_appointments is not None:
                for raw_appt in incoming_appointments:
                    appt = raw_appt if isinstance(raw_appt, AppointmentEntry) else AppointmentEntry.model_validate(raw_appt)
                    if appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or appt.location_id not in reachable:
                        raise ForbiddenMovementPlanError(
                            f"Target location '{appt.location_id}' is gated behind an undiscovered secret passage."
                        )
            if existing_plan is not None and existing_plan.appointments:
                hidden_existing = [
                    a for a in existing_plan.appointments if a.location_id not in reachable
                ]
                if hidden_existing:
                    eff_ids = {a.id for a in eff_appointments}
                    eff_appointments = [
                        *eff_appointments,
                        *(a for a in hidden_existing if a.id not in eff_ids),
                    ]
        if not eff_appointments:
            return []
        if not is_world_clock_parseable(world_ts):
            raise ValueError(
                "Dated appointments require a canonical YYYY-MM-DD HH:MM world clock."
            )
        for appt in eff_appointments:
            if appt.location_id not in valid_ids:
                raise ValueError(
                    f"Unknown location '{appt.location_id}' for world '{world.id}'."
                )
        return _sort_and_validate_appointments(eff_appointments)

    def _validate_and_build_movement_plan(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        existing_plan: MovementPlan | None = None,
        clear_route: bool = False,
        clear_routine: bool = False,
        clear_appointments: bool = False,
        mode: MovementPlanMode | None = None,
        target_location_ids: list[str] | None = None,
        route_stops: list[RouteStop] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        appointments: list[AppointmentEntry] | None = None,
        loop: bool | None = None,
        dwell_minutes: int | None = None,
        unit_speed_modifier: float | None = None,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
    ) -> MovementPlan | None:
        valid_ids = {loc.id for loc in world.locations}
        (
            eff_stops,
            eff_routine,
            eff_appointments,
            eff_loop,
            eff_dwell,
            eff_speed,
            k_links,
            b_links,
            explicit_empty_clear,
        ) = self._merge_movement_plan_inputs(
            existing_plan=existing_plan,
            clear_route=clear_route,
            clear_routine=clear_routine,
            clear_appointments=clear_appointments,
            mode=mode,
            target_location_ids=target_location_ids,
            route_stops=route_stops,
            routine_entries=routine_entries,
            appointments=appointments,
            loop=loop,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
        )
        if not unlock_lore and known_secret_links:
            raise ForbiddenMovementPlanError(
                "known_secret_links overrides require GM Mode (Unlock Lore)."
            )
        if not unlock_lore and known_secret_links is None and (
            clear_route or route_stops is not None or target_location_ids is not None
        ):
            k_links = []
        for ov in [*k_links, *b_links]:
            if ov.from_location_id not in valid_ids or ov.to_location_id not in valid_ids:
                raise ValueError("Movement link override references unknown location ID.")

        world_ts = leaf_turn.world_snapshot.world_timestamp
        reachable = (
            None
            if unlock_lore
            else self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn)
        )
        eff_appointments = self._validate_appointments_and_preserve_secrets(
            world=world,
            valid_ids=valid_ids,
            reachable=reachable,
            unlock_lore=unlock_lore,
            world_ts=world_ts,
            existing_plan=existing_plan,
            incoming_appointments=appointments,
            eff_appointments=eff_appointments,
        )

        if not eff_stops and not eff_routine and not eff_appointments:
            if explicit_empty_clear:
                return None
            if mode == "routine":
                raise ValueError("Daily routines require at least one scheduled stop.")
            raise ValueError("Movement plan must include at least one route stop, routine entry, or appointment.")

        if eff_routine:
            if not is_world_clock_parseable(world_ts):
                raise ValueError(
                    "Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock."
                )
            for entry in eff_routine:
                if entry.location_id not in valid_ids:
                    raise ValueError(
                        f"Unknown location '{entry.location_id}' for world '{world.id}'."
                    )

        if eff_stops:
            for stop in eff_stops:
                if stop.location_id not in valid_ids:
                    raise ValueError(f"Unknown location '{stop.location_id}' for world '{world.id}'.")
            unique_stops = list(dict.fromkeys(s.location_id for s in eff_stops))
            if eff_loop and len(unique_stops) < 2:
                if loop is True:
                    raise ValueError("Cyclic patrol loops require at least 2 distinct target locations.")
                eff_loop = False

        if not unlock_lore and reachable is not None:
            for entry in eff_routine:
                if entry.location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        f"Target location '{entry.location_id}' is gated behind an undiscovered secret passage."
                    )
            for stop in eff_stops:
                if stop.location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        f"Target location '{stop.location_id}' is gated behind an undiscovered secret passage."
                    )
            for ov in b_links:
                if ov.from_location_id not in reachable or ov.to_location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        "bypass_blocked_links overrides cannot reference secret-gated locations in Player Mode."
                    )

        return build_movement_plan(
            current_location_id=unit_location_id,
            route_stops=eff_stops,
            routine_entries=eff_routine,
            appointments=eff_appointments,
            edges=world.edges,
            valid_location_ids=valid_ids,
            loop=eff_loop,
            dwell_minutes=eff_dwell,
            unit_speed_modifier=eff_speed,
            known_secret_links=k_links,
            bypass_blocked_links=b_links,
            player_location_id=leaf_turn.world_snapshot.active_location_id,
            mode="manual" if eff_stops else "routine",
            world_timestamp=world_ts,
        )

    def _validate_and_build_movement_plan_from_spec(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        spec: dict[str, Any],
    ) -> MovementPlan | None:
        return self._validate_and_build_movement_plan(
            world=world,
            leaf_turn=leaf_turn,
            unlock_lore=unlock_lore,
            unit_location_id=unit_location_id,
            clear_route=bool(spec.get("clear_route", False)),
            clear_routine=bool(spec.get("clear_routine", False)),
            clear_appointments=bool(spec.get("clear_appointments", False)),
            mode=spec.get("mode"),
            target_location_ids=spec.get("target_location_ids"),
            route_stops=spec.get("route_stops"),
            routine_entries=spec.get("routine_entries"),
            appointments=spec.get("appointments"),
            loop=spec.get("loop"),
            dwell_minutes=spec.get("dwell_minutes"),
            unit_speed_modifier=spec.get("unit_speed_modifier"),
            known_secret_links=spec.get("known_secret_links"),
            bypass_blocked_links=spec.get("bypass_blocked_links"),
        )

    def _resolve_npc_party_creation_plan(
        self,
        *,
        world: Any,
        leaf_turn: Any,
        created: Any,
        unlock_lore: bool,
        movement_plan_spec: dict[str, Any] | None,
        inherit_leader_movement_plan: bool,
    ) -> MovementPlan | None:
        """Validate/build an explicit or leader-inherited movement plan for a newly formed NPC party."""
        if movement_plan_spec is not None and not movement_plan_spec.get("clear", False):
            raw_mode = movement_plan_spec.get("mode")
            raw_stops = movement_plan_spec.get("route_stops")
            raw_targets = movement_plan_spec.get("target_location_ids")
            raw_routine = movement_plan_spec.get("routine_entries")
            raw_appts = movement_plan_spec.get("appointments")
            return self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=unlock_lore,
                unit_location_id=created.location_id,
                clear_route=bool(movement_plan_spec.get("clear_route", False)),
                clear_routine=bool(movement_plan_spec.get("clear_routine", False)),
                clear_appointments=bool(movement_plan_spec.get("clear_appointments", False)),
                mode=raw_mode,
                target_location_ids=list(raw_targets) if raw_targets is not None else None,
                route_stops=[
                    RouteStop.model_validate(x)
                    for x in raw_stops
                ] if raw_stops is not None else None,
                routine_entries=[
                    RoutineEntry.model_validate(x)
                    for x in raw_routine
                ] if raw_routine is not None else None,
                appointments=[
                    AppointmentEntry.model_validate(x)
                    for x in raw_appts
                ] if raw_appts is not None else None,
                loop=movement_plan_spec.get("loop"),
                dwell_minutes=movement_plan_spec.get("dwell_minutes"),
                unit_speed_modifier=movement_plan_spec.get("unit_speed_modifier"),
                known_secret_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("known_secret_links") or [])
                ] if movement_plan_spec.get("known_secret_links") is not None else None,
                bypass_blocked_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("bypass_blocked_links") or [])
                ] if movement_plan_spec.get("bypass_blocked_links") is not None else None,
            )
        if not inherit_leader_movement_plan:
            return None
        leader_st = leaf_turn.character_states.get(created.leader_id)
        if leader_st is None or leader_st.movement_plan is None:
            return None
        raw_leader_plan = leader_st.movement_plan
        if not unlock_lore:
            if raw_leader_plan.known_secret_links:
                raise ForbiddenMovementPlanError(
                    "Cannot inherit a route with secret links in Player Mode."
                )
            reachable = self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn)
            routine_locs = [e.location_id for e in raw_leader_plan.routine_entries]
            appt_locs = [a.location_id for a in raw_leader_plan.appointments]
            if raw_leader_plan.delayed_target_location_id:
                routine_locs.append(raw_leader_plan.delayed_target_location_id)
            route_locs = [
                *[s.location_id for s in raw_leader_plan.route_stops],
                *raw_leader_plan.target_location_ids,
            ]
            if (
                any(tid not in reachable for tid in route_locs)
                or any(tid not in reachable for tid in routine_locs)
                or any(tid not in reachable for tid in appt_locs)
                or any(
                    ov.from_location_id not in reachable or ov.to_location_id not in reachable
                    for ov in raw_leader_plan.bypass_blocked_links
                )
            ):
                raise ForbiddenMovementPlanError(
                    "Cannot inherit a route targeting secret-gated locations in Player Mode."
                )
        return reroute_movement_plan_after_relocation(
            raw_leader_plan,
            created.location_id,
            world.edges,
            valid_location_ids={loc.id for loc in world.locations},
            player_location_id=leaf_turn.world_snapshot.active_location_id,
            force_resume=True,
            world_timestamp=leaf_turn.world_snapshot.world_timestamp,
        )

    def create_npc_party(
        self,
        campaign_id: str,
        member_ids: list[str],
        *,
        name: str | None = None,
        shared_goal: str | None = None,
        movement_plan_spec: dict[str, Any] | None = None,
        inherit_leader_movement_plan: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Create an NPC-only party in-place on the active leaf turn with optional movement plan."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        all_char_locations = {cid: st.current_location_id for cid, st in leaf_turn.character_states.items()}
        participant_ids = list(dict.fromkeys([campaign.character_id, *all_char_locations.keys()]))
        name_map = self._load_character_names(participant_ids)
        clean_member_ids = list(dict.fromkeys(str(m).strip() for m in member_ids if str(m).strip()))
        in_transit_ids = get_in_transit_character_ids(
            leaf_turn.world_snapshot.parties, leaf_turn.character_states
        )
        for mid in clean_member_ids:
            if mid in in_transit_ids:
                raise ValueError(
                    f"{name_map.get(mid, mid)} is currently in transit and cannot form a party until arriving."
                )

        preferred_leaders = (
            [
                cid
                for cid in clean_member_ids
                if (st := leaf_turn.character_states.get(cid)) is not None and st.movement_plan is not None
            ]
            if inherit_leader_movement_plan
            else []
        )
        updated_parties, created = create_npc_only_party(
            leaf_turn.world_snapshot.parties,
            member_ids=clean_member_ids,
            member_locations=all_char_locations,
            name=name,
            shared_goal=shared_goal,
            turn_id=leaf_turn.id,
            name_map=name_map,
            preferred_leader_ids=preferred_leaders,
        )

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(
            campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id
        )
        party_plan = self._resolve_npc_party_creation_plan(
            world=world,
            leaf_turn=leaf_turn,
            created=created,
            unlock_lore=bool(campaign.world_settings.unlock_lore),
            movement_plan_spec=movement_plan_spec,
            inherit_leader_movement_plan=inherit_leader_movement_plan,
        )
        if party_plan is not None:
            updated_parties = [
                p.model_copy(update={"movement_plan": party_plan}) if p.id == created.id else p
                for p in updated_parties
            ]

        conn = self._connect()
        try:
            conn.execute(
                "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            for mid in created.member_ids:
                st = leaf_turn.character_states.get(mid)
                if st is not None and st.movement_plan is not None:
                    paused = pause_plan_in_party(st.movement_plan, "paused_in_npc_party")
                    conn.execute(
                        "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                        (_dump_movement_plan_json(paused), leaf_turn.id, mid),
                    )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_party_movement_plan(
        self,
        campaign_id: str,
        party_id: str,
        *,
        clear: bool = False,
        clear_route: bool = False,
        clear_routine: bool = False,
        clear_appointments: bool = False,
        mode: MovementPlanMode | None = None,
        target_location_ids: list[str] | None = None,
        route_stops: list[RouteStop] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        appointments: list[AppointmentEntry] | None = None,
        loop: bool | None = None,
        dwell_minutes: int | None = None,
        unit_speed_modifier: float | None = None,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, or clear an off-screen NPC party's MovementPlan on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        target = next(
            (p for p in leaf_turn.world_snapshot.parties if p.id == party_id),
            None,
        )
        if target is None:
            raise KeyError(f"Party '{party_id}' not found on current turn")
        if USER_PARTY_MEMBER_ID in target.member_ids:
            raise ValueError("Cannot assign an autonomous off-screen movement plan to the player's party.")

        if clear:
            next_plan: MovementPlan | None = None
        else:
            branch_turns = self.get_branch_turn_chain(leaf_turn.id)
            valid_turn_ids = {t.id for t in branch_turns}
            world = self.get_world(
                campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
            )
            next_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                unit_location_id=target.location_id,
                existing_plan=target.movement_plan,
                clear_route=clear_route,
                clear_routine=clear_routine,
                clear_appointments=clear_appointments,
                mode=mode,
                target_location_ids=target_location_ids,
                route_stops=route_stops,
                routine_entries=routine_entries,
                appointments=appointments,
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
            )

        updated_parties = [
            p.model_copy(update={"movement_plan": next_plan}) if p.id == party_id else p
            for p in leaf_turn.world_snapshot.parties
        ]
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_character_movement_plan(
        self,
        campaign_id: str,
        character_id: str,
        *,
        clear: bool = False,
        clear_route: bool = False,
        clear_routine: bool = False,
        clear_appointments: bool = False,
        mode: MovementPlanMode | None = None,
        target_location_ids: list[str] | None = None,
        route_stops: list[RouteStop] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        appointments: list[AppointmentEntry] | None = None,
        loop: bool | None = None,
        dwell_minutes: int | None = None,
        unit_speed_modifier: float | None = None,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, or clear a character's personal MovementPlan (pausing cleanly if in a party)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(f"Character '{character_id}' not found on current turn")

        member_party = find_member_party(leaf_turn.world_snapshot.parties, character_id)

        if clear:
            next_plan: MovementPlan | None = None
        else:
            branch_turns = self.get_branch_turn_chain(leaf_turn.id)
            valid_turn_ids = {t.id for t in branch_turns}
            world = self.get_world(
                campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
            )
            next_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                unit_location_id=st.current_location_id,
                existing_plan=st.movement_plan,
                clear_route=clear_route,
                clear_routine=clear_routine,
                clear_appointments=clear_appointments,
                mode=mode,
                target_location_ids=target_location_ids,
                route_stops=route_stops,
                routine_entries=routine_entries,
                appointments=appointments,
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
            )
            if next_plan is not None and member_party is not None:
                pause_status = (
                    "paused_in_player_party"
                    if USER_PARTY_MEMBER_ID in member_party.member_ids
                    else "paused_in_npc_party"
                )
                next_plan = pause_plan_in_party(next_plan, pause_status)

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE character_states
                SET movement_plan_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (_dump_movement_plan_json(next_plan), leaf_turn.id, character_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def disband_party(
        self,
        campaign_id: str,
        party_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Disband an NPC-only party in-place on the active leaf turn (player parties must disband via turn)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        target = next(
            (p for p in leaf_turn.world_snapshot.parties if p.id == party_id),
            None,
        )
        if target is None:
            raise KeyError(f"Party '{party_id}' not found on current turn")
        if USER_PARTY_MEMBER_ID in target.member_ids:
            raise ValueError(
                "Player parties must be disbanded in-character via /party disband or the turn stream."
            )

        updated_parties, _delta = apply_party_disband(
            leaf_turn.world_snapshot.parties, party_id
        )
        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(
            campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id
        )
        valid_ids = {loc.id for loc in world.locations}
        resumed_plans: dict[str, MovementPlan | None] = {}
        for mid in target.member_ids:
            if mid == USER_PARTY_MEMBER_ID:
                continue
            st = leaf_turn.character_states.get(mid)
            if st is not None and st.movement_plan is not None and is_plan_paused_in_party(st.movement_plan):
                resumed_plans[mid] = reroute_movement_plan_after_relocation(
                    st.movement_plan,
                    st.current_location_id,
                    world.edges,
                    valid_location_ids=valid_ids,
                    player_location_id=leaf_turn.world_snapshot.active_location_id,
                    force_resume=True,
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                )

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            for mid, resumed in resumed_plans.items():
                conn.execute(
                    """
                    UPDATE character_states
                    SET movement_plan_json = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (_dump_movement_plan_json(resumed), leaf_turn.id, mid),
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
