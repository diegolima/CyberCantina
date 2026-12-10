"""Location containers, neighbors, and improvised location creation."""

from __future__ import annotations

import json
import sqlite3
from typing import Literal
import uuid
from app.errors import DomainBadRequestError
from app.schemas.turn import ImprovisedLinkSpec, ImprovisedLocationSpec
from app.schemas.world import (
    MAX_EDGE_DISTANCE_METERS,
    OPPOSITE_COMPASS,
    LocationContainer,
    LocationEdge,
    LocationNode,
    NeighborLocationView,
    WorldRecord,
    WorldUpdatePayload,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    pick_available_compass_direction,
)


class WorldLocationsMixin:
    """Location containers, neighbors, and improvised location creation."""

    @staticmethod
    def _insert_edge_row(
        conn: sqlite3.Connection,
        *,
        edge_id: str,
        world_id: str,
        from_location_id: str,
        to_location_id: str,
        direction_label: str,
        compass_direction: str | None,
        distance_meters: int,
        created_at_turn_id: str | None,
        speed_modifier: float = 1.0,
        travel_mode: str | None = None,
        obstacles: list[str] | None = None,
        is_blocked: bool = False,
        is_secret: bool = False,
        distance_mode: str = "flexible",
        is_vertical: bool = False,
    ) -> None:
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
                edge_id,
                world_id,
                from_location_id,
                to_location_id,
                direction_label,
                compass_direction,
                max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters))),
                normalize_edge_speed_modifier(speed_modifier),
                normalize_edge_travel_mode(travel_mode),
                json.dumps(normalize_edge_obstacles(obstacles or [])),
                1 if is_blocked else 0,
                1 if is_secret else 0,
                normalize_edge_distance_mode(distance_mode),
                1 if normalize_edge_is_vertical(is_vertical) else 0,
                created_at_turn_id,
            ),
        )

    def delete_location_container(
        self,
        world_id: str,
        container_id: str,
        *,
        reassign_to_container_id: str | None = None,
        unparent_children: bool = False,
        lore_disposal: Literal["delete", "reassign", "promote_to_world"] = "delete",
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Delete a container, enforcing child reassignment/unparenting and Level 1 lore disposal rules."""
        orig = self.get_world(world_id, base_only=True, owner_id=owner_id)
        cont_by_id = {c.id: c for c in orig.containers}
        target = cont_by_id.get(container_id)
        if not target:
            raise KeyError(f"Container '{container_id}' not found in world '{world_id}'")

        child_containers = [c for c in orig.containers if c.parent_container_id == container_id]
        child_locations = [loc for loc in orig.locations if loc.container_id == container_id]

        dest_container: LocationContainer | None = None
        if reassign_to_container_id is not None:
            if reassign_to_container_id == container_id:
                raise DomainBadRequestError("Cannot reassign children to the container being deleted.")
            dest_container = cont_by_id.get(reassign_to_container_id)
            if not dest_container:
                raise DomainBadRequestError(f"Target container '{reassign_to_container_id}' does not exist in world '{world_id}'.")

        if (child_containers or child_locations) and not dest_container and not unparent_children:
            raise DomainBadRequestError(
                f"Container '{target.name}' contains child nodes; specify reassign_to_container_id or confirm unparent_children."
            )

        if dest_container:
            for cc in child_containers:
                if cc.depth >= dest_container.depth:
                    raise DomainBadRequestError(
                        f"Child container '{cc.name}' (depth {cc.depth}) cannot be reassigned into '{dest_container.name}' (depth {dest_container.depth})."
                    )

        new_parent_for_children = dest_container.id if dest_container else None
        remaining_containers: list[LocationContainer] = []
        for c in orig.containers:
            if c.id == container_id:
                continue
            updated_c = c.model_copy(deep=True)
            if updated_c.parent_container_id == container_id:
                updated_c.parent_container_id = new_parent_for_children
            remaining_containers.append(updated_c)

        updated_locations: list[LocationNode] = []
        for loc in orig.locations:
            updated_loc = loc.model_copy(deep=True)
            if updated_loc.container_id == container_id:
                updated_loc.container_id = new_parent_for_children
                if new_parent_for_children is None:
                    updated_loc.is_entry_exit = False
            updated_locations.append(updated_loc)

        updated_world_lore = list(orig.lore_nodes)
        if target.depth == 1 and target.lore_nodes:
            if lore_disposal == "reassign":
                if not dest_container or dest_container.depth != 1:
                    raise DomainBadRequestError(
                        "Level 1 container lore can only be reassigned to a target container of depth 1."
                    )
                for rc in remaining_containers:
                    if rc.id == dest_container.id:
                        rc.lore_nodes = [
                            *rc.lore_nodes,
                            *[
                                ln.model_copy(
                                    update={"id": "", "container_id": dest_container.id, "location_id": None}
                                )
                                for ln in target.lore_nodes
                            ],
                        ]
                        break
            elif lore_disposal == "promote_to_world":
                for ln in target.lore_nodes:
                    if ln.category == "secret":
                        continue
                    updated_world_lore.append(
                        ln.model_copy(update={"id": "", "location_id": None, "container_id": None})
                    )
            elif lore_disposal != "delete":
                raise DomainBadRequestError(f"Unsupported lore_disposal mode '{lore_disposal}'.")

        payload = WorldUpdatePayload(
            name=orig.name,
            global_rules=orig.global_rules,
            containers=remaining_containers,
            locations=updated_locations,
            edges=orig.edges,
            lore_nodes=updated_world_lore,
            unsupported_fields=orig.unsupported_fields,
        )
        return self.update_world(world_id, payload, owner_id=owner_id)

    def convert_location_to_container(
        self,
        world_id: str,
        location_id: str,
        *,
        container_name: str | None = None,
        portal_name: str | None = None,
        migrate_lore: bool = True,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Wrap an existing Level 0 location inside a new Level 1 container (World Sheet Editor operation)."""
        orig = self.get_world(world_id, base_only=True, owner_id=owner_id)
        cont_by_id = {c.id: c for c in orig.containers}
        target_loc = next((loc for loc in orig.locations if loc.id == location_id), None)
        if not target_loc:
            raise KeyError(f"Location '{location_id}' not found in world '{world_id}'")

        parent_cont = cont_by_id.get(target_loc.container_id) if target_loc.container_id else None
        if parent_cont and parent_cont.depth <= 1:
            raise DomainBadRequestError(
                f"Cannot wrap '{target_loc.name}' into a Level 1 container because its parent '{parent_cont.name}' is already depth {parent_cont.depth}."
            )

        new_cont_id = f"cont_{uuid.uuid4().hex[:10]}"
        migrated_lore = (
            [
                ln.model_copy(update={"id": "", "location_id": None, "container_id": new_cont_id})
                for ln in target_loc.lore_nodes
            ]
            if migrate_lore
            else []
        )
        new_container = LocationContainer(
            id=new_cont_id,
            world_id=world_id,
            parent_container_id=target_loc.container_id,
            depth=1,
            name=(container_name or target_loc.name).strip(),
            description=target_loc.description or target_loc.summary,
            environmental_tags=list(target_loc.environmental_tags),
            lore_nodes=migrated_lore,
        )

        updated_locations: list[LocationNode] = []
        for loc in orig.locations:
            copied = loc.model_copy(deep=True)
            if copied.id == location_id:
                copied.container_id = new_cont_id
                copied.is_entry_exit = True
                if portal_name and portal_name.strip():
                    copied.name = portal_name.strip()
                if migrate_lore:
                    copied.lore_nodes = []
            updated_locations.append(copied)

        payload = WorldUpdatePayload(
            name=orig.name,
            global_rules=orig.global_rules,
            containers=[*orig.containers, new_container],
            locations=updated_locations,
            edges=orig.edges,
            lore_nodes=orig.lore_nodes,
            unsupported_fields=orig.unsupported_fields,
        )
        return self.update_world(world_id, payload, owner_id=owner_id)

    def get_location(
        self,
        location_id: str,
        *,
        campaign_id: str | None = None,
        valid_turn_ids: set[str] | None = None,
    ) -> LocationNode:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM location_nodes WHERE id = ?", (location_id,)
            ).fetchone()
            if not row:
                raise KeyError(f"Location '{location_id}' not found")
            loc = self._row_to_location(row)
            loc.lore_nodes = self._resolve_location_lore_map(
                conn,
                [location_id],
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
            ).get(location_id, [])
            loc.props = self._resolve_location_props_map(
                conn,
                [location_id],
                campaign_id=campaign_id,
            ).get(location_id, [])
            if loc.image_media_id:
                m_row = conn.execute(
                    "SELECT * FROM media_assets WHERE id = ?",
                    (loc.image_media_id,),
                ).fetchone()
                if m_row and m_row["media_type"] == "image" and self._asset_file_exists(m_row):
                    loc.image_url = self.build_public_or_asset_url(m_row)
                    loc.image_label = m_row["label"] or ""
                    vid_row = conn.execute(
                        "SELECT * FROM media_assets WHERE parent_image_id = ? AND media_type = 'video'",
                        (loc.image_media_id,),
                    ).fetchone()
                    if vid_row and self._asset_file_exists(vid_row):
                        loc.video_url = f"/api/media/assets/{vid_row['id']}"
                        loc.video_mime_type = vid_row["mime_type"]
                else:
                    loc.image_media_id = None
            return loc
        finally:
            conn.close()

    def get_neighbor_locations(
        self,
        world_id: str,
        active_location_id: str,
        valid_turn_ids: set[str] | None = None,
        *,
        campaign_id: str | None = None,
    ) -> list[NeighborLocationView]:
        """Return 1-hop connected locations visible on the current timeline branch."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    e.id AS edge_id,
                    e.direction_label,
                    e.compass_direction,
                    e.distance_meters,
                    e.speed_modifier,
                    e.travel_mode,
                    e.obstacles_json,
                    e.is_blocked,
                    e.is_secret,
                    e.created_at_turn_id AS edge_turn_id,
                    e.superseded_at_turn_id AS edge_superseded_turn_id,
                    loc.*
                FROM location_edges e
                JOIN location_nodes loc ON loc.id = e.to_location_id
                WHERE e.world_id = ? AND e.from_location_id = ?
                """,
                (world_id, active_location_id),
            ).fetchall()

            neighbors: list[NeighborLocationView] = []
            for r in rows:
                keys = r.keys()
                edge_turn = r["edge_turn_id"]
                edge_sup = r["edge_superseded_turn_id"]
                loc_turn = r["created_at_turn_id"]
                loc_sup = r["superseded_at_turn_id"] if "superseded_at_turn_id" in keys else None
                if valid_turn_ids is not None:
                    if edge_turn is not None and edge_turn not in valid_turn_ids:
                        continue
                    if edge_sup is not None and edge_sup in valid_turn_ids:
                        continue
                    if loc_turn is not None and loc_turn not in valid_turn_ids:
                        continue
                    if loc_sup is not None and loc_sup in valid_turn_ids:
                        continue
                elif edge_sup is not None or loc_sup is not None:
                    continue
                dest = self._row_to_location(r)
                cdir = normalize_compass_direction(r["compass_direction"], r["direction_label"])
                raw_obs = []
                if "obstacles_json" in keys and r["obstacles_json"]:
                    try:
                        raw_obs = json.loads(r["obstacles_json"] or "[]")
                    except Exception:
                        raw_obs = []
                neighbors.append(
                    NeighborLocationView(
                        edge_id=r["edge_id"],
                        direction_label=r["direction_label"],
                        compass_direction=cdir,
                        distance_meters=r["distance_meters"],
                        speed_modifier=normalize_edge_speed_modifier(
                            r["speed_modifier"] if "speed_modifier" in keys else 1.0
                        ),
                        travel_mode=normalize_edge_travel_mode(
                            r["travel_mode"] if "travel_mode" in keys else None
                        ),
                        obstacles=normalize_edge_obstacles(raw_obs),
                        is_blocked=bool(r["is_blocked"]) if "is_blocked" in keys else False,
                        is_secret=bool(r["is_secret"]) if "is_secret" in keys else False,
                        distance_mode=normalize_edge_distance_mode(
                            r["distance_mode"] if "distance_mode" in keys else "flexible"
                        ),
                        is_vertical=normalize_edge_is_vertical(
                            r["is_vertical"] if "is_vertical" in keys else False
                        ),
                        destination=dest,
                    )
                )

            if campaign_id and neighbors:
                _, overridden_dests = self._apply_campaign_spatial_overrides(
                    conn,
                    campaign_id=campaign_id,
                    valid_turn_ids=valid_turn_ids,
                    containers=[],
                    locations=[n.destination for n in neighbors],
                )
                dest_by_id = {d.id: d for d in overridden_dests}
                kept_neighbors: list[NeighborLocationView] = []
                for n in neighbors:
                    ov_dest = dest_by_id.get(n.destination.id)
                    if ov_dest is None:
                        continue
                    n.destination = ov_dest
                    kept_neighbors.append(n)
                neighbors = kept_neighbors

            if neighbors:
                loc_lore_map = self._resolve_location_lore_map(
                    conn,
                    [n.destination.id for n in neighbors],
                    campaign_id=campaign_id,
                    valid_turn_ids=valid_turn_ids,
                )
                for n in neighbors:
                    n.destination.lore_nodes = loc_lore_map.get(n.destination.id, [])
        finally:
            conn.close()

        return neighbors

    def add_improvised_location(
        self,
        *,
        world_id: str,
        from_location_id: str,
        created_at_turn_id: str,
        spec: ImprovisedLocationSpec,
        valid_turn_ids: set[str] | None = None,
    ) -> LocationNode:
        """Dynamically add a newly explored room directly to the Spatial Graph (allowing multi-edge compass slots)."""
        effective_turns: set[str] | None = None
        if valid_turn_ids is not None:
            effective_turns = set(valid_turn_ids) | {created_at_turn_id}
        else:
            try:
                chain = self.get_branch_turn_chain(created_at_turn_id)
                if chain:
                    effective_turns = {t.id for t in chain} | {created_at_turn_id}
            except Exception:
                effective_turns = None

        current_neighbors = self.get_neighbor_locations(
            world_id,
            from_location_id,
            valid_turn_ids=effective_turns,
        )
        from_loc = self.get_location(from_location_id)
        target_dir = normalize_compass_direction(
            spec.compass_direction,
            f"{spec.entry_direction_label} {spec.name}",
        )

        # Resolve container inheritance (climb one level only if exiting via an active portal)
        from_is_portal = bool(from_loc.is_entry_exit) or any(
            nb.destination.container_id != from_loc.container_id
            for nb in current_neighbors
        )
        new_container_id: str | None = from_loc.container_id
        if from_loc.container_id and from_is_portal and getattr(spec, "is_exterior", False):
            conn_cont = self._connect()
            try:
                c_row = conn_cont.execute(
                    "SELECT parent_container_id FROM location_containers WHERE id = ?",
                    (from_loc.container_id,),
                ).fetchone()
                new_container_id = c_row["parent_container_id"] if c_row else None
            finally:
                conn_cont.close()

        has_explicit_dir = "compass_direction" in spec.model_fields_set and bool(spec.compass_direction)
        if has_explicit_dir:
            assigned_dir = target_dir
        else:
            occupied_dirs = {
                nb.compass_direction
                for nb in current_neighbors
                if nb.compass_direction is not None
            }
            assigned_dir = pick_available_compass_direction(target_dir, occupied_dirs)
        rev_dir = OPPOSITE_COMPASS[assigned_dir]

        new_loc_id = f"loc_{uuid.uuid4().hex[:10]}"
        fwd_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        rev_edge_id = f"edge_{uuid.uuid4().hex[:10]}"

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO location_nodes (
                    id, world_id, created_at_turn_id, container_id, name, summary,
                    description, environmental_tags_json, is_starting_location, is_entry_exit
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
                """,
                (
                    new_loc_id,
                    world_id,
                    created_at_turn_id,
                    new_container_id,
                    spec.name,
                    spec.summary,
                    spec.description,
                    json.dumps(spec.environmental_tags),
                ),
            )
            self._insert_edge_row(
                conn,
                edge_id=fwd_edge_id,
                world_id=world_id,
                from_location_id=from_location_id,
                to_location_id=new_loc_id,
                direction_label=spec.entry_direction_label,
                compass_direction=assigned_dir,
                distance_meters=spec.distance_meters,
                distance_mode=spec.distance_mode,
                is_vertical=spec.is_vertical,
                created_at_turn_id=created_at_turn_id,
            )
            self._insert_edge_row(
                conn,
                edge_id=rev_edge_id,
                world_id=world_id,
                from_location_id=new_loc_id,
                to_location_id=from_location_id,
                direction_label=spec.return_direction_label,
                compass_direction=rev_dir,
                distance_meters=spec.distance_meters,
                distance_mode=spec.distance_mode,
                is_vertical=spec.is_vertical,
                created_at_turn_id=created_at_turn_id,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_location(new_loc_id)

    def add_improvised_link(
        self,
        *,
        world_id: str,
        from_location_id: str,
        to_location_id: str,
        created_at_turn_id: str,
        spec: ImprovisedLinkSpec,
        valid_turn_ids: set[str] | None = None,
    ) -> tuple[LocationEdge, bool]:
        """Connect two existing locations branch-safely with a newly improvised direct route."""
        if from_location_id == to_location_id:
            raise DomainBadRequestError("Cannot create an improvised link from a location to itself")

        effective_turns: set[str] | None = None
        if valid_turn_ids is not None:
            effective_turns = set(valid_turn_ids) | {created_at_turn_id}
        else:
            try:
                chain = self.get_branch_turn_chain(created_at_turn_id)
                if chain:
                    effective_turns = {t.id for t in chain} | {created_at_turn_id}
            except Exception:
                effective_turns = None

        from_neighbors = self.get_neighbor_locations(
            world_id,
            from_location_id,
            valid_turn_ids=effective_turns,
        )
        # Idempotent guard: reuse existing direct edge if already connected
        existing_direct = next(
            (nb for nb in from_neighbors if nb.destination.id == to_location_id),
            None,
        )
        if existing_direct is not None:
            world_now = self.get_world(world_id, valid_turn_ids=effective_turns)
            existing_edge = next(
                (e for e in world_now.edges if e.id == existing_direct.edge_id),
                LocationEdge(
                    id=existing_direct.edge_id,
                    world_id=world_id,
                    from_location_id=from_location_id,
                    to_location_id=to_location_id,
                    direction_label=existing_direct.direction_label,
                    compass_direction=existing_direct.compass_direction,
                    distance_meters=existing_direct.distance_meters,
                    speed_modifier=existing_direct.speed_modifier,
                    travel_mode=existing_direct.travel_mode,
                    obstacles=existing_direct.obstacles,
                    is_blocked=existing_direct.is_blocked,
                    is_secret=existing_direct.is_secret,
                    distance_mode=existing_direct.distance_mode,
                    is_vertical=existing_direct.is_vertical,
                ),
            )
            return existing_edge, False

        from_loc = self.get_location(from_location_id)
        to_loc = self.get_location(to_location_id)
        target_dir = normalize_compass_direction(
            spec.compass_direction,
            f"{spec.entry_direction_label} {to_loc.name}",
        )

        actual_from_id = from_location_id
        actual_from_name = from_loc.name
        actual_from_neighbors = from_neighbors

        to_neighbors = self.get_neighbor_locations(
            world_id,
            to_location_id,
            valid_turn_ids=effective_turns,
        )

        has_explicit_dir = "compass_direction" in spec.model_fields_set and bool(spec.compass_direction)
        if has_explicit_dir:
            assigned_dir = target_dir
        else:
            from_occupied = {
                nb.compass_direction
                for nb in actual_from_neighbors
                if nb.compass_direction is not None
            }
            assigned_dir = pick_available_compass_direction(target_dir, from_occupied)

        desired_rev_dir = OPPOSITE_COMPASS[assigned_dir]
        if has_explicit_dir:
            rev_dir = desired_rev_dir
        else:
            to_occupied = {
                nb.compass_direction
                for nb in to_neighbors
                if nb.compass_direction is not None
            }
            rev_dir = pick_available_compass_direction(desired_rev_dir, to_occupied)

        fwd_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        rev_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        fwd_label = (spec.entry_direction_label or "").strip() or f"Route to {to_loc.name}"
        rev_label = (spec.return_direction_label or "").strip() or f"Return to {actual_from_name}"

        conn = self._connect()
        try:
            self._insert_edge_row(
                conn,
                edge_id=fwd_edge_id,
                world_id=world_id,
                from_location_id=actual_from_id,
                to_location_id=to_location_id,
                direction_label=fwd_label,
                compass_direction=assigned_dir,
                distance_meters=spec.distance_meters,
                speed_modifier=spec.speed_modifier,
                travel_mode=spec.travel_mode,
                distance_mode=spec.distance_mode,
                is_vertical=spec.is_vertical,
                created_at_turn_id=created_at_turn_id,
            )
            has_rev = any(nb.destination.id == actual_from_id for nb in to_neighbors)
            if not has_rev:
                self._insert_edge_row(
                    conn,
                    edge_id=rev_edge_id,
                    world_id=world_id,
                    from_location_id=to_location_id,
                    to_location_id=actual_from_id,
                    direction_label=rev_label,
                    compass_direction=rev_dir,
                    distance_meters=spec.distance_meters,
                    speed_modifier=spec.speed_modifier,
                    travel_mode=spec.travel_mode,
                    distance_mode=spec.distance_mode,
                    is_vertical=spec.is_vertical,
                    created_at_turn_id=created_at_turn_id,
                )
            conn.commit()
        finally:
            conn.close()

        return (
            LocationEdge(
                id=fwd_edge_id,
                world_id=world_id,
                from_location_id=actual_from_id,
                to_location_id=to_location_id,
                direction_label=fwd_label,
                compass_direction=assigned_dir,
                distance_meters=spec.distance_meters,
                speed_modifier=normalize_edge_speed_modifier(spec.speed_modifier),
                travel_mode=normalize_edge_travel_mode(spec.travel_mode),
                obstacles=[],
                is_blocked=False,
                is_secret=False,
                distance_mode=normalize_edge_distance_mode(spec.distance_mode),
                is_vertical=normalize_edge_is_vertical(spec.is_vertical),
                created_at_turn_id=created_at_turn_id,
            ),
            True,
        )
