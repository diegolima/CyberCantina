"""NPC party creation/disbanding and campaign movement plan mutations."""

from __future__ import annotations

import json
from typing import Any, Literal

from app.db.repos.base import ForbiddenMovementPlanError, _dump_movement_plan_json
from app.db.repos.campaign_spatial.appointment_groups import (
    apply_standalone_end_appointment,
    persist_plan_and_mirror_updates_conn,
    reconcile_incoming_appointments_against_existing,
    sync_mirror_and_group_updates,
)
from app.db.repos.campaign_spatial.plan_merge import merge_movement_plan_inputs
from app.db.repos.fog_of_war import resolve_pov_discovered_state_for_turn
from app.engine.movement import (
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
    is_world_clock_parseable,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties import apply_party_disband, create_npc_only_party, find_member_party
from app.engine.spatial_access import resolve_unit_traversable_edges
from app.schemas.actor_identity import controlled_actor_ids
from app.schemas.party import (
    AppointmentEndRequestReason,
    AppointmentEntry,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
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
        campaign: Any = None,
    ) -> set[str]:
        if campaign is not None:
            _, pov_disc, pov_loc_id = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
            raw_revealed, raw_visited = pov_disc.revealed_edge_ids, pov_disc.visited_location_ids
        else:
            pov_st = leaf_turn.character_states.get(leaf_turn.pov_actor_id) if leaf_turn.pov_actor_id else None
            raw_revealed = pov_st.discovered_state.revealed_edge_ids if pov_st is not None else leaf_turn.world_snapshot.revealed_edge_ids
            raw_visited = pov_st.discovered_state.visited_location_ids if pov_st is not None else (leaf_turn.world_snapshot.visited_location_ids or ())
            pov_loc_id = pov_st.current_location_id if (pov_st is not None and pov_st.current_location_id) else leaf_turn.world_snapshot.active_location_id
        start_loc_id = next((loc.id for loc in world.locations if loc.is_starting_location), world.locations[0].id if world.locations else pov_loc_id)
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(world.id, raw_revealed)
        return compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=raw_visited,
            current_location_id=pov_loc_id,
        )

    @staticmethod
    def _validate_stops_routine_and_player_secrets(
        *,
        world: WorldRecord,
        valid_ids: set[str],
        world_ts: str | None,
        eff_appointments: list[AppointmentEntry],
        eff_stops: list[RouteStop],
        eff_routine: list[RoutineEntry],
        eff_loop: bool,
        loop: bool | None,
        b_links: list[MovementLinkOverride],
        unlock_lore: bool,
        reachable: set[str] | None,
    ) -> bool:
        if eff_appointments:
            if not is_world_clock_parseable(world_ts):
                raise ValueError("Dated appointments require a canonical YYYY-MM-DD HH:MM world clock.")
            for appt in eff_appointments:
                if appt.location_id not in valid_ids:
                    raise ValueError(f"Unknown location '{appt.location_id}' for world '{world.id}'.")
        if eff_routine:
            if not is_world_clock_parseable(world_ts):
                raise ValueError("Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock.")
            for entry in eff_routine:
                if entry.location_id not in valid_ids:
                    raise ValueError(f"Unknown location '{entry.location_id}' for world '{world.id}'.")
        if eff_stops:
            for stop in eff_stops:
                if stop.location_id not in valid_ids:
                    raise ValueError(f"Unknown location '{stop.location_id}' for world '{world.id}'.")
            if eff_loop and len(list(dict.fromkeys(s.location_id for s in eff_stops))) < 2:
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
        return eff_loop

    def _validate_and_prepare_appointment_plan(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        owner_kind: Literal["party", "solo"] = "solo",
        owner_id: str = "",
        existing_plan: MovementPlan | None = None,
        clear_all: bool = False,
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
        depart_next_turn: bool | None = None,
    ) -> tuple[MovementPlan | None, set[str], dict[str, AppointmentEndRequestReason], set[str], set[str] | None]:
        valid_ids = {loc.id for loc in world.locations}
        (
            eff_stops, eff_routine, _raw_appts, eff_loop, eff_dwell, eff_speed,
            k_links, b_links, explicit_empty_clear, eff_depart_next_turn,
        ) = merge_movement_plan_inputs(
            existing_plan=existing_plan, clear_route=clear_route or clear_all,
            clear_routine=clear_routine or clear_all, clear_appointments=clear_appointments or clear_all,
            mode=mode, target_location_ids=target_location_ids, route_stops=route_stops,
            routine_entries=routine_entries, appointments=appointments, loop=loop,
            dwell_minutes=dwell_minutes, unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links, bypass_blocked_links=bypass_blocked_links,
            depart_next_turn=depart_next_turn,
        )
        if not unlock_lore and known_secret_links:
            raise ForbiddenMovementPlanError("known_secret_links overrides require GM Mode (Unlock Lore).")
        if not unlock_lore and known_secret_links is None and (clear_all or clear_route or route_stops is not None or target_location_ids is not None):
            k_links = []
        for ov in [*k_links, *b_links]:
            if ov.from_location_id not in valid_ids or ov.to_location_id not in valid_ids:
                raise ValueError("Movement link override references unknown location ID.")

        world_ts = leaf_turn.world_snapshot.world_timestamp
        reachable = None if unlock_lore else self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn)
        has_new_edited_route = bool(
            not clear_all and not clear_route and (route_stops is not None or target_location_ids is not None)
            and eff_stops and (existing_plan is None or eff_stops != existing_plan.route_stops)
        )
        eff_appointments, ended_gids, ended_reasons, deleted_pending_gids = reconcile_incoming_appointments_against_existing(
            owner_kind=owner_kind, owner_id=owner_id,
            existing_appointments=existing_plan.appointments if existing_plan else [],
            incoming_appointments=appointments, clear_all=clear_all, clear_appointments=clear_appointments,
            has_new_edited_route=has_new_edited_route, world_ts=world_ts,
            parties=leaf_turn.world_snapshot.parties,
            valid_char_ids=set(leaf_turn.character_states.keys()),
            valid_party_ids={p.id for p in leaf_turn.world_snapshot.parties},
            unlock_lore=unlock_lore, reachable=reachable,
        )

        if not eff_stops and not eff_routine and not eff_appointments:
            if explicit_empty_clear or clear_all:
                return None, ended_gids, ended_reasons, deleted_pending_gids, reachable
            if mode == "routine":
                raise ValueError("Daily routines require at least one scheduled stop.")
            raise ValueError("Movement plan must include at least one route stop, routine entry, or appointment.")

        eff_loop = self._validate_stops_routine_and_player_secrets(
            world=world, valid_ids=valid_ids, world_ts=world_ts, eff_appointments=eff_appointments,
            eff_stops=eff_stops, eff_routine=eff_routine, eff_loop=eff_loop, loop=loop,
            b_links=b_links, unlock_lore=unlock_lore, reachable=reachable,
        )
        unit_member_states: list[Any] = []
        if owner_kind == "party":
            party_obj = next((p for p in (leaf_turn.world_snapshot.parties or []) if p.id == owner_id), None)
            if party_obj is not None:
                c_ids = controlled_actor_ids(leaf_turn.pov_actor_id)
                unit_member_states = [
                    leaf_turn.character_states[m]
                    for m in party_obj.member_ids
                    if m not in c_ids and m in (leaf_turn.character_states or {})
                ]
        elif owner_id and owner_id in (leaf_turn.character_states or {}):
            unit_member_states = [leaf_turn.character_states[owner_id]]
        unit_edges = resolve_unit_traversable_edges(
            world.edges,
            edge_block_overrides=getattr(leaf_turn.world_snapshot, "edge_block_overrides", None),
            member_states=unit_member_states,
        )
        built = build_movement_plan(
            current_location_id=unit_location_id, route_stops=eff_stops, routine_entries=eff_routine,
            appointments=eff_appointments, edges=unit_edges, valid_location_ids=valid_ids,
            loop=eff_loop, dwell_minutes=eff_dwell, unit_speed_modifier=eff_speed,
            known_secret_links=k_links, bypass_blocked_links=b_links,
            active_appointment_id=existing_plan.active_appointment_id if existing_plan else None,
            route_suspended_by_appointment_id=(
                None if (clear_all or has_new_edited_route) else (existing_plan.route_suspended_by_appointment_id if existing_plan else None)
            ),
            player_location_id=leaf_turn.world_snapshot.active_location_id,
            mode="manual" if eff_stops else "routine", world_timestamp=world_ts, depart_next_turn=eff_depart_next_turn,
            location_names={loc.id: loc.name for loc in world.locations},
        )
        return built, ended_gids, ended_reasons, deleted_pending_gids, reachable

    def _validate_and_build_movement_plan(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        owner_kind: Literal["party", "solo"] = "solo",
        owner_id: str = "",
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
        depart_next_turn: bool | None = None,
    ) -> MovementPlan | None:
        built, _, _, _, _ = self._validate_and_prepare_appointment_plan(
            world=world,
            leaf_turn=leaf_turn,
            unlock_lore=unlock_lore,
            unit_location_id=unit_location_id,
            owner_kind=owner_kind,
            owner_id=owner_id,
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
            depart_next_turn=depart_next_turn,
        )
        return built

    def _validate_and_build_movement_plan_from_spec(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        spec: dict[str, Any],
        owner_id: str = "",
    ) -> MovementPlan | None:
        return self._validate_and_build_movement_plan(
            world=world,
            leaf_turn=leaf_turn,
            unlock_lore=unlock_lore,
            unit_location_id=unit_location_id,
            owner_kind="solo",
            owner_id=owner_id,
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
            depart_next_turn=spec.get("depart_next_turn"),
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
                owner_kind="party",
                owner_id=created.id,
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
                depart_next_turn=movement_plan_spec.get("depart_next_turn"),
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
        participant_ids = list(
            dict.fromkeys([*([campaign.character_id] if campaign.character_id else []), *all_char_locations.keys()])
        )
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
            player_actor_id=campaign.active_pov_actor_id,
            persona_character_id=campaign.persona_character_id,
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
        char_mirror_updates: dict[str, MovementPlan | None] = {}
        unlock_lore = bool(campaign.world_settings.unlock_lore)
        mirror_flag = bool((movement_plan_spec or {}).get("mirror_to_attendees", True))
        if party_plan is not None and party_plan.appointments and mirror_flag:
            reachable = None if unlock_lore else self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn, campaign=campaign)
            c_ids = controlled_actor_ids(campaign.persona_character_id, campaign.active_pov_actor_id)
            party_plan, mirrored_p_map, char_mirror_updates = sync_mirror_and_group_updates(
                owner_kind="party",
                owner_id=created.id,
                next_owner_plan=party_plan,
                ended_gids=set(),
                ended_reasons={},
                deleted_pending_gids=set(),
                mirror_to_attendees=True,
                unlock_lore=unlock_lore,
                reachable=reachable,
                parties=updated_parties,
                character_states=leaf_turn.character_states,
                character_names=name_map,
                world=world,
                valid_ids={loc.id for loc in world.locations},
                active_loc_id=leaf_turn.world_snapshot.active_location_id,
                world_ts=leaf_turn.world_snapshot.world_timestamp,
                controlled_ids=c_ids,
            )
            updated_parties = [mirrored_p_map.get(p.id, p) for p in updated_parties]
        if party_plan is not None:
            updated_parties = [
                p.model_copy(update={"movement_plan": party_plan}) if p.id == created.id else p
                for p in updated_parties
            ]

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            for mid in created.member_ids:
                st = leaf_turn.character_states.get(mid)
                if mid in char_mirror_updates:
                    base_mp = char_mirror_updates[mid]
                    paused = pause_plan_in_party(base_mp, "paused_in_npc_party") if base_mp is not None else None
                    conn.execute(
                        "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                        (_dump_movement_plan_json(paused), leaf_turn.id, mid),
                    )
                elif st is not None and st.movement_plan is not None:
                    paused = pause_plan_in_party(st.movement_plan, "paused_in_npc_party")
                    conn.execute(
                        "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                        (_dump_movement_plan_json(paused), leaf_turn.id, mid),
                    )
            for cid, cplan in char_mirror_updates.items():
                if cid not in created.member_ids:
                    conn.execute(
                        "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                        (_dump_movement_plan_json(cplan), leaf_turn.id, cid),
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
        depart_next_turn: bool | None = None,
        mirror_to_attendees: bool = True,
        end_appointment_id: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, end, or clear an off-screen NPC party's MovementPlan on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        target = next((p for p in leaf_turn.world_snapshot.parties if p.id == party_id), None)
        if target is None:
            raise KeyError(f"Party '{party_id}' not found on current turn")
        c_ids = controlled_actor_ids(campaign.persona_character_id, campaign.active_pov_actor_id)
        if any(m in c_ids for m in target.member_ids):
            raise ValueError("Cannot assign an autonomous off-screen movement plan to the player's party.")

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id)
        unlock_lore = bool(campaign.world_settings.unlock_lore)
        world_ts = leaf_turn.world_snapshot.world_timestamp
        if end_appointment_id:
            next_plan, ended_gids, ended_reasons = apply_standalone_end_appointment(
                existing_plan=target.movement_plan, end_appointment_id=end_appointment_id, world_ts=world_ts,
            )
            deleted_pending_gids: set[str] = set()
            reachable = None if unlock_lore else self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn, campaign=campaign)
        else:
            next_plan, ended_gids, ended_reasons, deleted_pending_gids, reachable = self._validate_and_prepare_appointment_plan(
                world=world, leaf_turn=leaf_turn, unlock_lore=unlock_lore, unit_location_id=target.location_id,
                owner_kind="party", owner_id=party_id, existing_plan=target.movement_plan, clear_all=clear,
                clear_route=clear_route, clear_routine=clear_routine, clear_appointments=clear_appointments,
                mode=mode, target_location_ids=target_location_ids, route_stops=route_stops,
                routine_entries=routine_entries, appointments=appointments, loop=loop, dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier, known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links, depart_next_turn=depart_next_turn,
            )

        char_names = self._load_character_names(list(leaf_turn.character_states.keys()))
        final_owner_plan, mirrored_parties, char_plan_updates = sync_mirror_and_group_updates(
            owner_kind="party", owner_id=party_id, next_owner_plan=next_plan,
            ended_gids=ended_gids, ended_reasons=ended_reasons, deleted_pending_gids=deleted_pending_gids,
            mirror_to_attendees=mirror_to_attendees, unlock_lore=unlock_lore, reachable=reachable,
            parties=leaf_turn.world_snapshot.parties, character_states=leaf_turn.character_states,
            character_names=char_names, world=world, valid_ids={loc.id for loc in world.locations},
            active_loc_id=leaf_turn.world_snapshot.active_location_id, world_ts=world_ts,
            controlled_ids=c_ids,
        )
        updated_parties = [
            p.model_copy(update={"movement_plan": final_owner_plan}) if p.id == party_id else mirrored_parties.get(p.id, p)
            for p in leaf_turn.world_snapshot.parties
        ]
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            persist_plan_and_mirror_updates_conn(
                conn, leaf_turn_id=leaf_turn.id, final_parties=updated_parties,
                parties_changed=True, char_plan_updates=char_plan_updates,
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
        depart_next_turn: bool | None = None,
        mirror_to_attendees: bool = True,
        end_appointment_id: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, end, or clear a character's personal MovementPlan (pausing cleanly if in a party)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(f"Character '{character_id}' not found on current turn")

        member_party = find_member_party(leaf_turn.world_snapshot.parties, character_id)
        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id)
        unlock_lore = bool(campaign.world_settings.unlock_lore)
        world_ts = leaf_turn.world_snapshot.world_timestamp
        if end_appointment_id:
            next_plan, ended_gids, ended_reasons = apply_standalone_end_appointment(
                existing_plan=st.movement_plan, end_appointment_id=end_appointment_id, world_ts=world_ts,
            )
            deleted_pending_gids: set[str] = set()
            reachable = None if unlock_lore else self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn)
        else:
            next_plan, ended_gids, ended_reasons, deleted_pending_gids, reachable = self._validate_and_prepare_appointment_plan(
                world=world, leaf_turn=leaf_turn, unlock_lore=unlock_lore, unit_location_id=st.current_location_id,
                owner_kind="solo", owner_id=character_id, existing_plan=st.movement_plan, clear_all=clear,
                clear_route=clear_route, clear_routine=clear_routine, clear_appointments=clear_appointments,
                mode=mode, target_location_ids=target_location_ids, route_stops=route_stops,
                routine_entries=routine_entries, appointments=appointments, loop=loop, dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier, known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links, depart_next_turn=depart_next_turn,
            )

        char_names = self._load_character_names(list(leaf_turn.character_states.keys()))
        c_ids = controlled_actor_ids(campaign.persona_character_id, campaign.active_pov_actor_id)
        final_owner_plan, mirrored_parties, char_plan_updates = sync_mirror_and_group_updates(
            owner_kind="solo", owner_id=character_id, next_owner_plan=next_plan,
            ended_gids=ended_gids, ended_reasons=ended_reasons, deleted_pending_gids=deleted_pending_gids,
            mirror_to_attendees=mirror_to_attendees, unlock_lore=unlock_lore, reachable=reachable,
            parties=leaf_turn.world_snapshot.parties, character_states=leaf_turn.character_states,
            character_names=char_names, world=world, valid_ids={loc.id for loc in world.locations},
            active_loc_id=leaf_turn.world_snapshot.active_location_id, world_ts=world_ts,
            controlled_ids=c_ids,
        )
        if final_owner_plan is not None and member_party is not None:
            pause_status = "paused_in_player_party" if any(m in c_ids for m in member_party.member_ids) else "paused_in_npc_party"
            final_owner_plan = pause_plan_in_party(final_owner_plan, pause_status)
        all_char_updates = {**char_plan_updates, character_id: final_owner_plan}
        final_parties = [mirrored_parties.get(p.id, p) for p in leaf_turn.world_snapshot.parties]
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            persist_plan_and_mirror_updates_conn(
                conn, leaf_turn_id=leaf_turn.id, final_parties=final_parties,
                parties_changed=bool(mirrored_parties), char_plan_updates=all_char_updates,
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
        c_ids = controlled_actor_ids(campaign.persona_character_id, campaign.active_pov_actor_id)
        if any(m in c_ids for m in target.member_ids):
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
            if mid in c_ids:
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
