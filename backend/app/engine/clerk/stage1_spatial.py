"""Phase 5 clerk Stage 1: spatial transition resolution, duplicate-name guard, and geometry clamping."""

from __future__ import annotations

from app.engine.clerk.context import ClerkTurnContext
from app.engine.spatial_geometry import (
    CandidateKnownLocation,
    TravelCues,
    extract_travel_cues,
    normalize_location_name_key,
)
from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY
from app.schemas.turn import ImprovisedLinkSpec, WorldPostTurnDelta
from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    MAX_EDGE_DISTANCE_METERS,
    WALKING_METERS_PER_MINUTE,
    NeighborLocationView,
    derive_travel_minutes,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_speed_modifier,
)


def _derive_duration_meters(duration_minutes: float, eff_speed: float) -> int:
    return max(
        1,
        min(
            MAX_EDGE_DISTANCE_METERS,
            int(round(duration_minutes * WALKING_METERS_PER_MINUTE * eff_speed)),
        ),
    )


def _min_minutes_for_neighbor(neighbor: NeighborLocationView | None) -> int:
    if neighbor is None:
        return 0
    eff_speed = normalize_edge_speed_modifier(neighbor.speed_modifier)
    raw_travel_minutes = neighbor.distance_meters / (WALKING_METERS_PER_MINUTE * eff_speed)
    if raw_travel_minutes < 0.5:
        return 0
    return min(
        MAX_TURN_ELAPSED_MINUTES_SANITY,
        derive_travel_minutes(neighbor.distance_meters, eff_speed),
    )


def _apply_duplicate_name_guard(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    neighbor_by_norm_name: dict[str, NeighborLocationView],
    candidate_by_norm_name: dict[str, CandidateKnownLocation],
    travel_cues: TravelCues,
) -> None:
    if world_delta.transition_type != "improvise_new" or world_delta.improvised_location is None:
        return
    norm_imp = normalize_location_name_key(world_delta.improvised_location.name)
    if not norm_imp:
        return
    if norm_imp in neighbor_by_norm_name:
        matched_nb = neighbor_by_norm_name[norm_imp]
        world_delta.transition_type = "move_existing"
        world_delta.target_location_id = matched_nb.destination.id
        world_delta.improvised_location = None
        return
    if norm_imp not in candidate_by_norm_name:
        return

    matched_cand = candidate_by_norm_name[norm_imp]
    msg_low_dup = ctx.completed_turn.user_message.lower()
    is_retrace_dup = (
        any(kw in msg_low_dup for kw in ("back through", "retrace", "return along", "via the"))
        and matched_cand.shortest_path is not None
    )
    if is_retrace_dup:
        world_delta.transition_type = "move_existing"
        world_delta.target_location_id = matched_cand.location.id
        world_delta.improvised_location = None
        return

    imp_old = world_delta.improvised_location
    world_delta.transition_type = "connect_existing"
    world_delta.target_location_id = matched_cand.location.id
    world_delta.improvised_link = ImprovisedLinkSpec(
        to_location_id=matched_cand.location.id,
        entry_direction_label=imp_old.entry_direction_label,
        return_direction_label=imp_old.return_direction_label,
        compass_direction=imp_old.compass_direction,
        distance_meters=imp_old.distance_meters,
        speed_modifier=travel_cues.speed_modifier or DEFAULT_EDGE_SPEED_MODIFIER,
        distance_mode=imp_old.distance_mode,
        is_vertical=imp_old.is_vertical,
    )
    world_delta.improvised_location = None


def _calibrate_connect_existing_link(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    cand: CandidateKnownLocation,
    travel_cues: TravelCues,
) -> tuple[ImprovisedLinkSpec, float]:
    had_explicit_link = world_delta.improvised_link is not None
    link_spec = (
        world_delta.improvised_link.model_copy()
        if world_delta.improvised_link is not None
        else ImprovisedLinkSpec(
            to_location_id=cand.location.id,
            entry_direction_label=f"Route to {cand.location.name}",
            return_direction_label=f"Back to {ctx.active_location.name}",
        )
    )
    link_spec.to_location_id = cand.location.id
    if travel_cues.is_non_euclidean:
        link_spec.distance_mode = "non_euclidean"
    elif link_spec.distance_mode == "flexible" and travel_cues.is_vertical:
        link_spec.is_vertical = True
    if (
        abs(link_spec.speed_modifier - DEFAULT_EDGE_SPEED_MODIFIER) < 1e-6
        and travel_cues.speed_modifier is not None
    ):
        link_spec.speed_modifier = travel_cues.speed_modifier
    eff_speed = normalize_edge_speed_modifier(link_spec.speed_modifier)

    if not had_explicit_link:
        if travel_cues.distance_meters is not None:
            link_spec.distance_meters = travel_cues.distance_meters
        elif travel_cues.duration_minutes is not None:
            link_spec.distance_meters = _derive_duration_meters(
                travel_cues.duration_minutes, eff_speed
            )

    if (
        normalize_edge_distance_mode(link_spec.distance_mode) != "non_euclidean"
        and not normalize_edge_is_vertical(link_spec.is_vertical)
        and cand.geometric_offset is not None
    ):
        raw_requested_m = link_spec.distance_meters
        if (
            raw_requested_m == 100
            and travel_cues.duration_minutes is not None
            and abs(
                round(travel_cues.duration_minutes * WALKING_METERS_PER_MINUTE * eff_speed)
                - 100
            )
            > 25
        ):
            raw_requested_m = _derive_duration_meters(travel_cues.duration_minutes, eff_speed)
        geo_m = cand.geometric_offset.distance_meters
        if abs(raw_requested_m - geo_m) >= 25 or (
            geo_m > 0 and abs(raw_requested_m - geo_m) / geo_m > 0.10
        ):
            link_spec.clamped_from_meters = raw_requested_m
        link_spec.distance_meters = geo_m
        link_spec.compass_direction = normalize_compass_direction(
            cand.geometric_offset.bearing
        )
    elif travel_cues.distance_meters is not None and abs(
        link_spec.distance_meters - travel_cues.distance_meters
    ) > max(10, 0.25 * travel_cues.distance_meters):
        link_spec.distance_meters = travel_cues.distance_meters
    elif (
        travel_cues.duration_minutes is not None
        and link_spec.distance_mode != "non_euclidean"
        and not link_spec.is_vertical
    ):
        exp_m = _derive_duration_meters(travel_cues.duration_minutes, eff_speed)
        if (
            link_spec.distance_meters in (20, 50, 100)
            or link_spec.distance_meters < exp_m * 0.5
            or link_spec.distance_meters > exp_m * 2.0
        ):
            link_spec.distance_meters = exp_m

    return link_spec, eff_speed


def _handle_connect_existing(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    candidate_by_id: dict[str, CandidateKnownLocation],
    travel_cues: TravelCues,
) -> None:
    target_conn_id = world_delta.target_location_id or (
        world_delta.improvised_link.to_location_id if world_delta.improvised_link else None
    )
    if target_conn_id in ctx.valid_neighbor_ids:
        world_delta.transition_type = "move_existing"
        world_delta.target_location_id = target_conn_id
        world_delta.improvised_link = None
        ctx.new_location_id = target_conn_id  # type: ignore[assignment]
        ctx.moved_neighbor = next(
            (n for n in ctx.neighbors if n.destination.id == ctx.new_location_id),
            None,
        )
        ctx.min_travel_minutes = _min_minutes_for_neighbor(ctx.moved_neighbor)
        return

    if target_conn_id not in candidate_by_id:
        return
    cand = candidate_by_id[target_conn_id]
    if cand.has_hidden_secret_direct_edge and not ctx.gm_unlocked_spatial:
        if cand.shortest_path is not None:
            world_delta.transition_type = "move_existing"
            world_delta.target_location_id = cand.location.id
            world_delta.improvised_link = None
            ctx.new_location_id = cand.location.id
            ctx.traversed_location_ids = list(cand.shortest_path.path_node_ids)
            ctx.min_travel_minutes = min(
                MAX_TURN_ELAPSED_MINUTES_SANITY,
                cand.shortest_path.total_travel_minutes,
            )
        else:
            world_delta.transition_type = "stay"
            world_delta.target_location_id = None
            world_delta.improvised_link = None
        return

    link_spec, eff_speed = _calibrate_connect_existing_link(ctx, world_delta, cand, travel_cues)
    created_edge, _created = ctx.repo.add_improvised_link(
        world_id=ctx.world_id,
        from_location_id=ctx.active_location.id,
        to_location_id=cand.location.id,
        created_at_turn_id=ctx.completed_turn.id,
        spec=link_spec,
        valid_turn_ids=ctx.valid_turn_ids,
    )
    link_spec.distance_meters = created_edge.distance_meters
    if created_edge.compass_direction is not None:
        link_spec.compass_direction = created_edge.compass_direction
    world_delta.target_location_id = cand.location.id
    world_delta.improvised_link = link_spec
    ctx.new_location_id = cand.location.id
    ctx.min_travel_minutes = min(
        MAX_TURN_ELAPSED_MINUTES_SANITY,
        derive_travel_minutes(link_spec.distance_meters, eff_speed),
    )


def _handle_improvise_new(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    travel_cues: TravelCues,
) -> None:
    assert world_delta.improvised_location is not None
    imp_spec = world_delta.improvised_location.model_copy()
    if travel_cues.is_non_euclidean and imp_spec.distance_mode == "flexible":
        imp_spec.distance_mode = "non_euclidean"
    if travel_cues.is_vertical and not imp_spec.is_vertical:
        imp_spec.is_vertical = True
    eff_speed = normalize_edge_speed_modifier(
        travel_cues.speed_modifier or DEFAULT_EDGE_SPEED_MODIFIER
    )
    if travel_cues.distance_meters is not None:
        if abs(imp_spec.distance_meters - travel_cues.distance_meters) > max(
            10, 0.25 * travel_cues.distance_meters
        ):
            imp_spec.distance_meters = travel_cues.distance_meters
    elif (
        travel_cues.duration_minutes is not None
        and imp_spec.distance_mode != "non_euclidean"
        and not imp_spec.is_vertical
    ):
        expected_m = _derive_duration_meters(travel_cues.duration_minutes, eff_speed)
        if (
            imp_spec.distance_meters in (20, 50, 100)
            or imp_spec.distance_meters < expected_m * 0.5
            or imp_spec.distance_meters > expected_m * 2.0
        ):
            imp_spec.distance_meters = expected_m

    world_delta.improvised_location = imp_spec
    created_loc = ctx.repo.add_improvised_location(
        world_id=ctx.world_id,
        from_location_id=ctx.active_location.id,
        created_at_turn_id=ctx.completed_turn.id,
        spec=imp_spec,
        valid_turn_ids=ctx.valid_turn_ids,
    )
    ctx.new_location_id = created_loc.id
    world_delta.target_location_id = created_loc.id
    raw_imp_min = imp_spec.distance_meters / (WALKING_METERS_PER_MINUTE * eff_speed)
    if raw_imp_min >= 0.5:
        ctx.min_travel_minutes = min(
            MAX_TURN_ELAPSED_MINUTES_SANITY,
            derive_travel_minutes(imp_spec.distance_meters, eff_speed),
        )


def resolve_spatial_transition(ctx: ClerkTurnContext) -> None:
    """Resolve `new_location_id`, traversed path nodes, improvised links/locations, and min travel minutes."""
    world_delta = ctx.world_delta
    ctx.new_location_id = ctx.active_location.id
    valid_neighbor_ids = {n.destination.id for n in ctx.neighbors}
    ctx.valid_neighbor_ids = valid_neighbor_ids
    ctx.moved_neighbor = None
    ctx.traversed_location_ids = []
    ctx.min_travel_minutes = 0

    neighbor_by_norm_name: dict[str, NeighborLocationView] = {
        normalize_location_name_key(n.destination.name): n
        for n in ctx.neighbors
        if normalize_location_name_key(n.destination.name)
    }
    candidate_by_id: dict[str, CandidateKnownLocation] = {
        c.location.id: c for c in ctx.candidate_known_locations
    }
    candidate_by_norm_name: dict[str, CandidateKnownLocation] = {
        normalize_location_name_key(c.location.name): c
        for c in ctx.candidate_known_locations
        if normalize_location_name_key(c.location.name)
    }
    travel_cues = extract_travel_cues(
        f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}"
    )

    _apply_duplicate_name_guard(
        ctx, world_delta, neighbor_by_norm_name, candidate_by_norm_name, travel_cues
    )

    if world_delta.transition_type == "move_existing":
        if world_delta.target_location_id in valid_neighbor_ids:
            ctx.new_location_id = world_delta.target_location_id  # type: ignore[assignment]
            ctx.moved_neighbor = next(
                (n for n in ctx.neighbors if n.destination.id == ctx.new_location_id),
                None,
            )
            ctx.min_travel_minutes = _min_minutes_for_neighbor(ctx.moved_neighbor)
        elif (
            world_delta.target_location_id in candidate_by_id
            and candidate_by_id[world_delta.target_location_id].shortest_path is not None
        ):
            cand = candidate_by_id[world_delta.target_location_id]
            assert cand.shortest_path is not None
            ctx.new_location_id = cand.location.id
            ctx.traversed_location_ids = list(cand.shortest_path.path_node_ids)
            ctx.min_travel_minutes = min(
                MAX_TURN_ELAPSED_MINUTES_SANITY,
                cand.shortest_path.total_travel_minutes,
            )
    elif world_delta.transition_type == "connect_existing":
        _handle_connect_existing(ctx, world_delta, candidate_by_id, travel_cues)
    elif (
        world_delta.transition_type == "improvise_new"
        and world_delta.improvised_location is not None
    ):
        _handle_improvise_new(ctx, world_delta, travel_cues)
