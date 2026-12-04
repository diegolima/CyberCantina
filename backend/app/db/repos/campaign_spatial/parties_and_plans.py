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
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    RoutineEntry,
    USER_PARTY_MEMBER_ID,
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

    def _validate_and_build_movement_plan(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] = (),
        routine_entries: list[RoutineEntry] = (),
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
    ) -> MovementPlan:
        valid_ids = {loc.id for loc in world.locations}
        k_links = list(known_secret_links or [])
        b_links = list(bypass_blocked_links or [])
        if not unlock_lore and k_links:
            raise ForbiddenMovementPlanError(
                "known_secret_links overrides require GM Mode (Unlock Lore)."
            )

        for ov in [*k_links, *b_links]:
            if ov.from_location_id not in valid_ids or ov.to_location_id not in valid_ids:
                raise ValueError("Movement link override references unknown location ID.")

        if mode == "routine":
            world_ts = leaf_turn.world_snapshot.world_timestamp
            if not is_world_clock_parseable(world_ts):
                raise ValueError(
                    "Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock."
                )
            parsed_entries = [
                e if isinstance(e, RoutineEntry) else RoutineEntry.model_validate(e)
                for e in (routine_entries or [])
            ]
            if not parsed_entries:
                raise ValueError("Daily routines require at least one scheduled stop.")
            for entry in parsed_entries:
                if entry.location_id not in valid_ids:
                    raise ValueError(
                        f"Unknown location '{entry.location_id}' for world '{world.id}'."
                    )
            if not unlock_lore:
                reachable = self._resolve_player_reachable_ids(
                    world=world,
                    leaf_turn=leaf_turn,
                )
                for entry in parsed_entries:
                    if entry.location_id not in reachable:
                        raise ForbiddenMovementPlanError(
                            f"Target location '{entry.location_id}' is gated behind an undiscovered secret passage."
                        )
                for ov in b_links:
                    if ov.from_location_id not in reachable or ov.to_location_id not in reachable:
                        raise ForbiddenMovementPlanError(
                            "bypass_blocked_links overrides cannot reference secret-gated locations in Player Mode."
                        )
            return build_movement_plan(
                current_location_id=unit_location_id,
                edges=world.edges,
                valid_location_ids=valid_ids,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=k_links,
                bypass_blocked_links=b_links,
                player_location_id=leaf_turn.world_snapshot.active_location_id,
                mode="routine",
                routine_entries=parsed_entries,
                world_timestamp=world_ts,
            )

        collapsed: list[str] = []
        for raw in target_location_ids:
            cid = str(raw or "").strip()
            if cid and (not collapsed or collapsed[-1] != cid):
                collapsed.append(cid)
        if not collapsed:
            raise ValueError("Movement plan must include at least one target location ID.")

        for tid in collapsed:
            if tid not in valid_ids:
                raise ValueError(f"Unknown location '{tid}' for world '{world.id}'.")

        unique_targets = list(dict.fromkeys(collapsed))
        if loop and len(unique_targets) < 2:
            raise ValueError("Cyclic patrol loops require at least 2 distinct target locations.")

        if not unlock_lore:
            reachable = self._resolve_player_reachable_ids(
                world=world,
                leaf_turn=leaf_turn,
            )
            for tid in collapsed:
                if tid not in reachable:
                    raise ForbiddenMovementPlanError(
                        f"Target location '{tid}' is gated behind an undiscovered secret passage."
                    )
            for ov in b_links:
                if ov.from_location_id not in reachable or ov.to_location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        "bypass_blocked_links overrides cannot reference secret-gated locations in Player Mode."
                    )

        return build_movement_plan(
            current_location_id=unit_location_id,
            target_location_ids=collapsed,
            edges=world.edges,
            valid_location_ids=valid_ids,
            loop=loop,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=k_links,
            bypass_blocked_links=b_links,
            player_location_id=leaf_turn.world_snapshot.active_location_id,
            mode="manual",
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
            raw_mode = movement_plan_spec.get("mode", "manual")
            eff_mode: MovementPlanMode = "routine" if raw_mode == "routine" else "manual"
            return self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=unlock_lore,
                unit_location_id=created.location_id,
                mode=eff_mode,
                target_location_ids=list(movement_plan_spec.get("target_location_ids") or []),
                routine_entries=[
                    RoutineEntry.model_validate(x)
                    for x in (movement_plan_spec.get("routine_entries") or [])
                ],
                loop=bool(movement_plan_spec.get("loop", False)),
                dwell_minutes=int(movement_plan_spec.get("dwell_minutes", 0)),
                unit_speed_modifier=float(movement_plan_spec.get("unit_speed_modifier", 1.0)),
                known_secret_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("known_secret_links") or [])
                ],
                bypass_blocked_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("bypass_blocked_links") or [])
                ],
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
            routine_locs = (
                [e.location_id for e in raw_leader_plan.routine_entries]
                if raw_leader_plan.mode == "routine"
                else []
            )
            if raw_leader_plan.mode == "routine" and raw_leader_plan.delayed_target_location_id:
                routine_locs.append(raw_leader_plan.delayed_target_location_id)
            if (
                any(tid not in reachable for tid in raw_leader_plan.target_location_ids)
                or any(tid not in reachable for tid in routine_locs)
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
                conn.execute(
                    "UPDATE character_states SET movement_plan_json = NULL WHERE turn_id = ? AND character_id = ?",
                    (leaf_turn.id, mid),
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
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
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
                mode=mode,
                target_location_ids=list(target_location_ids or []),
                routine_entries=list(routine_entries or []),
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
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, or clear a solo NPC's MovementPlan on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(f"Character '{character_id}' not found on current turn")

        member_party = find_member_party(leaf_turn.world_snapshot.parties, character_id)
        if member_party is not None:
            raise ValueError(
                f"Character '{character_id}' currently belongs to a party; set the route on that party or relocate them solo first."
            )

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
                mode=mode,
                target_location_ids=list(target_location_ids or []),
                routine_entries=list(routine_entries or []),
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
            )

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
