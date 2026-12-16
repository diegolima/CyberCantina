"""Campaign linked-location creation and branch-safe edge CRUD mixin."""

from __future__ import annotations

import json
import sqlite3
import uuid

from app.db.repos.fog_of_war import (
    resolve_pov_discovered_state_for_turn,
    sync_actor_discovered_field_conn,
)
from app.schemas.turn import CampaignStateBundle, ImprovisedLocationSpec
from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_EXTERIOR_DISTANCE_METERS,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    DEFAULT_INTERIOR_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    OPPOSITE_COMPASS,
    LocationEdge,
    is_edge_revealed,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
)


class CampaignEdgesMixin:
    """Branch-safe campaign location-edge creation, updates, reveal toggles, and removal."""

    def create_linked_location(
        self,
        campaign_id: str,
        *,
        from_location_id: str,
        name: str,
        description: str,
        environmental_tags: list[str],
        compass_direction: str,
        distance_meters: int | None = None,
        summary: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Manually create a new room linked to from_location_id, bound to the active leaf turn (branch-safe).

        Respects the 8-neighbor cap: if from_location_id is full, a directional Passage Hub is used.
        """
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        clean_name = name.strip()
        clean_desc = description.strip()
        if not clean_name:
            raise ValueError("Location name is required")
        if not clean_desc:
            raise ValueError("Sensory description is required")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)
        if from_location_id not in {loc.id for loc in world.locations}:
            raise ValueError(
                f"Location '{from_location_id}' is not visible on the active timeline of this campaign"
            )

        cdir = normalize_compass_direction(compass_direction)
        from_loc = self.get_location(from_location_id)
        tags = [t.strip() for t in environmental_tags if t.strip()]
        default_meters = (
            DEFAULT_INTERIOR_DISTANCE_METERS
            if from_loc.container_id
            else DEFAULT_FALLBACK_DISTANCE_METERS
        )
        resolved_meters = (
            default_meters
            if distance_meters is None
            else max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))
        )
        spec = ImprovisedLocationSpec(
            name=clean_name,
            summary=(summary or clean_desc.split(".")[0].strip() or clean_name)[:200],
            description=clean_desc,
            environmental_tags=tags,
            entry_direction_label=f"Passage to {clean_name}",
            return_direction_label=f"Back to {from_loc.name}",
            compass_direction=cdir,
            distance_meters=resolved_meters,
        )
        self.add_improvised_location(
            world_id=campaign.world_id,
            from_location_id=from_location_id,
            created_at_turn_id=campaign.active_leaf_turn_id,
            spec=spec,
            valid_turn_ids=valid_turn_ids,
        )
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    @staticmethod
    def _insert_connected_edges_conn(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        turn_id: str,
        from_location_id: str,
        to_location_id: str,
        from_name: str,
        to_name: str,
        cdir: str,
        resolved_meters: int,
        direction_label: str | None,
        bidirectional: bool,
        speed_modifier: float,
        travel_mode: str | None,
        obstacles: list[str] | None,
        is_blocked: bool,
        reciprocal_is_blocked: bool | None = None,
        is_secret: bool,
        distance_mode: str,
        is_vertical: bool,
        existing_edges: list[LocationEdge],
    ) -> None:
        """Insert forward and optional reciprocal edge rows on the active turn."""
        fwd_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        fwd_label = (
            direction_label.strip() if direction_label and direction_label.strip() else f"Passage to {to_name}"
        )
        norm_speed = normalize_edge_speed_modifier(speed_modifier)
        norm_mode = normalize_edge_travel_mode(travel_mode)
        norm_obstacles_json = json.dumps(normalize_edge_obstacles(obstacles or []))
        blocked_int = 1 if is_blocked else 0
        rev_blocked_int = (
            blocked_int
            if reciprocal_is_blocked is None
            else (1 if reciprocal_is_blocked else 0)
        )
        secret_int = 1 if is_secret else 0
        norm_dist_mode = normalize_edge_distance_mode(distance_mode)
        vertical_int = 1 if normalize_edge_is_vertical(is_vertical) else 0
        sql = """
            INSERT INTO location_edges (
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction, distance_meters,
                speed_modifier, travel_mode, obstacles_json,
                is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        conn.execute(
            sql,
            (
                fwd_edge_id, world_id, from_location_id, to_location_id, fwd_label, cdir,
                resolved_meters, norm_speed, norm_mode, norm_obstacles_json, blocked_int,
                secret_int, norm_dist_mode, vertical_int, turn_id,
            ),
        )
        if bidirectional:
            has_rev = any(
                e.from_location_id == to_location_id and e.to_location_id == from_location_id
                for e in existing_edges
            )
            if not has_rev:
                rev_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
                rev_dir = OPPOSITE_COMPASS.get(cdir, "S")
                conn.execute(
                    sql,
                    (
                        rev_edge_id, world_id, to_location_id, from_location_id,
                        f"Return passage to {from_name}", rev_dir, resolved_meters, norm_speed,
                        norm_mode, norm_obstacles_json, rev_blocked_int, secret_int,
                        norm_dist_mode, vertical_int, turn_id,
                    ),
                )

    def connect_campaign_locations(
        self,
        campaign_id: str,
        *,
        from_location_id: str,
        to_location_id: str,
        compass_direction: str = "N",
        distance_meters: int | None = None,
        direction_label: str | None = None,
        bidirectional: bool = True,
        speed_modifier: float = DEFAULT_EDGE_SPEED_MODIFIER,
        travel_mode: str | None = None,
        obstacles: list[str] | None = None,
        is_blocked: bool = False,
        reciprocal_is_blocked: bool | None = None,
        is_secret: bool = False,
        distance_mode: str = "flexible",
        is_vertical: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Connect two existing map locations on the campaign's active timeline."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        if is_secret:
            self._require_gm_lore_unlocked(campaign)
        if from_location_id == to_location_id:
            raise ValueError("Cannot connect a location to itself")

        cdir = normalize_compass_direction(compass_direction)
        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        world = self.get_world(campaign.world_id, valid_turn_ids={t.id for t in branch_turns})
        loc_by_id = {loc.id: loc for loc in world.locations}
        if from_location_id not in loc_by_id:
            raise ValueError(f"Location '{from_location_id}' is not visible on the active timeline")
        if to_location_id not in loc_by_id:
            raise ValueError(f"Location '{to_location_id}' is not visible on the active timeline")

        from_loc, to_loc = loc_by_id[from_location_id], loc_by_id[to_location_id]
        if distance_meters is None:
            if from_loc.container_id and from_loc.container_id == to_loc.container_id:
                resolved_meters = DEFAULT_INTERIOR_DISTANCE_METERS
            elif from_loc.container_id != to_loc.container_id:
                resolved_meters = DEFAULT_EXTERIOR_DISTANCE_METERS
            else:
                resolved_meters = DEFAULT_FALLBACK_DISTANCE_METERS
        else:
            resolved_meters = max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))

        for e in world.edges:
            if e.from_location_id == from_location_id and e.to_location_id == to_location_id:
                raise ValueError(
                    f"A passage already exists from '{from_loc.name}' to '{to_loc.name}'"
                )

        conn = self._connect()
        try:
            self._insert_connected_edges_conn(
                conn,
                world_id=campaign.world_id,
                turn_id=campaign.active_leaf_turn_id,
                from_location_id=from_location_id,
                to_location_id=to_location_id,
                from_name=from_loc.name,
                to_name=to_loc.name,
                cdir=cdir,
                resolved_meters=resolved_meters,
                direction_label=direction_label,
                bidirectional=bidirectional,
                speed_modifier=speed_modifier,
                travel_mode=travel_mode,
                obstacles=obstacles,
                is_blocked=is_blocked,
                reciprocal_is_blocked=reciprocal_is_blocked,
                is_secret=is_secret,
                distance_mode=distance_mode,
                is_vertical=is_vertical,
                existing_edges=world.edges,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def _apply_edge_updates_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        leaf_turn_id: str,
        target_edge_id: str,
        edges_to_update: list[LocationEdge],
        distance_meters: int | None,
        speed_modifier: float | None,
        travel_mode: str | None,
        travel_mode_provided: bool,
        obstacles: list[str] | None,
        is_blocked: bool | None,
        reciprocal_is_blocked: bool | None = None,
        is_secret: bool | None,
        distance_mode: str | None,
        is_vertical: bool | None,
        direction_label: str | None,
        reciprocal_direction_label: str | None,
    ) -> None:
        """Apply property updates branch-safely to target and optional reciprocal edges."""
        remapped_edges: list[tuple[str, str]] = []
        for edge in edges_to_update:
            is_primary = edge.id == target_edge_id
            next_dist = (
                max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))
                if distance_meters is not None
                else edge.distance_meters
            )
            next_speed = (
                normalize_edge_speed_modifier(speed_modifier)
                if speed_modifier is not None
                else edge.speed_modifier
            )
            next_mode = normalize_edge_travel_mode(travel_mode) if travel_mode_provided else edge.travel_mode
            next_obs = normalize_edge_obstacles(obstacles) if obstacles is not None else list(edge.obstacles)
            target_blocked = is_blocked if is_primary or reciprocal_is_blocked is None else reciprocal_is_blocked
            next_blocked = bool(target_blocked) if target_blocked is not None else bool(edge.is_blocked)
            next_secret = bool(is_secret) if is_secret is not None else bool(edge.is_secret)
            next_distance_mode = (
                normalize_edge_distance_mode(distance_mode)
                if distance_mode is not None
                else normalize_edge_distance_mode(getattr(edge, "distance_mode", "flexible"))
            )
            next_is_vertical = (
                normalize_edge_is_vertical(is_vertical)
                if is_vertical is not None
                else normalize_edge_is_vertical(getattr(edge, "is_vertical", False))
            )
            if is_primary and direction_label is not None:
                next_label = direction_label.strip() or edge.direction_label
            elif not is_primary and reciprocal_direction_label is not None:
                next_label = reciprocal_direction_label.strip() or edge.direction_label
            else:
                next_label = edge.direction_label

            if edge.created_at_turn_id == leaf_turn_id:
                conn.execute(
                    """
                    UPDATE location_edges
                    SET direction_label = ?, distance_meters = ?, speed_modifier = ?,
                        travel_mode = ?, obstacles_json = ?, is_blocked = ?, is_secret = ?,
                        distance_mode = ?, is_vertical = ?
                    WHERE id = ?
                    """,
                    (
                        next_label, next_dist, next_speed, next_mode, json.dumps(next_obs),
                        1 if next_blocked else 0, 1 if next_secret else 0, next_distance_mode,
                        1 if next_is_vertical else 0, edge.id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE location_edges SET superseded_at_turn_id = ? WHERE id = ?",
                    (leaf_turn_id, edge.id),
                )
                new_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO location_edges (
                        id, world_id, from_location_id, to_location_id,
                        direction_label, compass_direction, distance_meters,
                        speed_modifier, travel_mode, obstacles_json,
                        is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_edge_id, edge.world_id, edge.from_location_id, edge.to_location_id,
                        next_label, edge.compass_direction, next_dist, next_speed, next_mode,
                        json.dumps(next_obs), 1 if next_blocked else 0, 1 if next_secret else 0,
                        next_distance_mode, 1 if next_is_vertical else 0, leaf_turn_id,
                    ),
                )
                remapped_edges.append((edge.id, new_edge_id))

        self._remap_revealed_edge_ids_in_snapshot(
            conn, turn_id=leaf_turn_id, world_id=world_id, remapped_edges=remapped_edges
        )

    def update_campaign_edge(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        distance_meters: int | None = None,
        speed_modifier: float | None = None,
        travel_mode: str | None = None,
        travel_mode_provided: bool = False,
        obstacles: list[str] | None = None,
        is_blocked: bool | None = None,
        reciprocal_is_blocked: bool | None = None,
        is_secret: bool | None = None,
        distance_mode: str | None = None,
        is_vertical: bool | None = None,
        direction_label: str | None = None,
        reciprocal_direction_label: str | None = None,
        update_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Update properties of an existing link (and its reciprocal) branch-safely on the active timeline."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        leaf_turn = branch_turns[-1]
        world = self.get_world(campaign.world_id, valid_turn_ids={t.id for t in branch_turns})
        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")

        gm_unlocked = bool(campaign.world_settings.unlock_lore)
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id, pov_disc.revealed_edge_ids
        )
        if (
            target_edge.is_secret
            and not gm_unlocked
            and not is_edge_revealed(
                target_edge.id, target_edge.from_location_id, target_edge.to_location_id,
                revealed_ids, revealed_pairs,
            )
        ):
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")
        if is_secret is not None and bool(is_secret) != bool(target_edge.is_secret):
            self._require_gm_lore_unlocked(campaign)

        edges_to_update: list[LocationEdge] = [target_edge]
        if update_reciprocal:
            edges_to_update.extend(
                e
                for e in world.edges
                if e.from_location_id == target_edge.to_location_id
                and e.to_location_id == target_edge.from_location_id
                and e.id != target_edge.id
            )

        conn = self._connect()
        try:
            self._apply_edge_updates_conn(
                conn,
                world_id=campaign.world_id,
                leaf_turn_id=leaf_turn_id,
                target_edge_id=target_edge.id,
                edges_to_update=edges_to_update,
                distance_meters=distance_meters,
                speed_modifier=speed_modifier,
                travel_mode=travel_mode,
                travel_mode_provided=travel_mode_provided,
                obstacles=obstacles,
                is_blocked=is_blocked,
                reciprocal_is_blocked=reciprocal_is_blocked,
                is_secret=is_secret,
                distance_mode=distance_mode,
                is_vertical=is_vertical,
                direction_label=direction_label,
                reciprocal_direction_label=reciprocal_direction_label,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_campaign_edge_distance(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        distance_meters: int,
        update_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Update distance (distance_meters) of an existing edge on the active timeline."""
        return self.update_campaign_edge(
            campaign_id,
            edge_id=edge_id,
            distance_meters=distance_meters,
            update_reciprocal=update_reciprocal,
            owner_id=owner_id,
        )

    def toggle_campaign_edge_reveal(
        self,
        campaign_id: str,
        edge_id: str,
        *,
        revealed: bool,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Manually reveal or hide a secret link pair at the active leaf turn (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        leaf_turn = branch_turns[-1]
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)

        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' not found in campaign '{campaign_id}'")
        if not target_edge.is_secret:
            raise ValueError("Only secret links can be marked revealed or hidden.")

        pair_ids: list[str] = [target_edge.id]
        for e in world.edges:
            if (
                e.from_location_id == target_edge.to_location_id
                and e.to_location_id == target_edge.from_location_id
                and e.id not in pair_ids
            ):
                pair_ids.append(e.id)

        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        conn = self._connect()
        try:
            ws_row = conn.execute(
                "SELECT revealed_edge_ids_json FROM world_state_snapshots WHERE turn_id = ?",
                (leaf_turn_id,),
            ).fetchone()
            ws_existing: list[str] = []
            if ws_row and ws_row["revealed_edge_ids_json"]:
                try:
                    ws_existing = json.loads(ws_row["revealed_edge_ids_json"] or "[]")
                except Exception:
                    ws_existing = []
            existing_revealed = list(dict.fromkeys([*ws_existing, *pov_disc.revealed_edge_ids]))

            if revealed:
                next_revealed = list(dict.fromkeys([*existing_revealed, *pair_ids]))
            else:
                hist_rows = conn.execute(
                    """
                    SELECT id FROM location_edges
                    WHERE world_id = ?
                      AND (
                          (from_location_id = ? AND to_location_id = ?)
                          OR (from_location_id = ? AND to_location_id = ?)
                      )
                    """,
                    (
                        campaign.world_id,
                        target_edge.from_location_id,
                        target_edge.to_location_id,
                        target_edge.to_location_id,
                        target_edge.from_location_id,
                    ),
                ).fetchall()
                drop_ids = set(pair_ids) | {str(r["id"]) for r in hist_rows}
                next_revealed = [rid for rid in existing_revealed if rid not in drop_ids]

            conn.execute(
                "UPDATE world_state_snapshots SET revealed_edge_ids_json = ? WHERE turn_id = ?",
                (json.dumps(next_revealed), leaf_turn_id),
            )
            sync_actor_discovered_field_conn(
                conn,
                turn_id=leaf_turn_id,
                campaign_id=campaign_id,
                field_name="revealed_edge_ids",
                values=next_revealed,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def remove_campaign_edge(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        remove_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Remove a link on the active timeline, ensuring each location retains at least one connection."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)

        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")

        edges_to_remove = [target_edge]
        if remove_reciprocal:
            for e in world.edges:
                if (
                    e.from_location_id == target_edge.to_location_id
                    and e.to_location_id == target_edge.from_location_id
                    and e.id != target_edge.id
                ):
                    edges_to_remove.append(e)

        remove_ids = {e.id for e in edges_to_remove}
        remaining_edges = [e for e in world.edges if e.id not in remove_ids]

        # Determine starting hub
        starting_hub = next(
            (loc for loc in world.locations if loc.is_starting_location),
            world.locations[0] if world.locations else None,
        )
        if not starting_hub:
            raise ValueError("No locations exist in this world")

        # Build adjacency graph of remaining edges (undirected spatial traversal)
        adj: dict[str, set[str]] = {}
        for e in remaining_edges:
            adj.setdefault(e.from_location_id, set()).add(e.to_location_id)
            adj.setdefault(e.to_location_id, set()).add(e.from_location_id)

        # BFS from starting hub to ensure no disconnected islands are formed
        reachable: set[str] = {starting_hub.id}
        queue = [starting_hub.id]
        while queue:
            curr = queue.pop(0)
            for neighbor_id in adj.get(curr, set()):
                if neighbor_id not in reachable:
                    reachable.add(neighbor_id)
                    queue.append(neighbor_id)

        # Both linked locations must retain a valid path to the starting hub
        if target_edge.from_location_id not in reachable or target_edge.to_location_id not in reachable:
            raise ValueError(
                "Cannot remove link: both locations must retain a valid path to the starting hub."
            )

        conn = self._connect()
        try:
            for edge in edges_to_remove:
                if edge.created_at_turn_id == campaign.active_leaf_turn_id:
                    conn.execute("DELETE FROM location_edges WHERE id = ?", (edge.id,))
                else:
                    conn.execute(
                        """
                        UPDATE location_edges
                        SET superseded_at_turn_id = ?
                        WHERE id = ?
                        """,
                        (campaign.active_leaf_turn_id, edge.id),
                    )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
