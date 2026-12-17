"""Phase 5 clerk Stage 2: world clock advancement, scene flags, secret/edge reveals, and prop claims."""

from __future__ import annotations

from app.config import settings
from app.db.repos.arrival_descriptions import build_first_visit_arrival_bundle
from app.engine.character_agent import item_names_match_word_bounded
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.gossip import merge_scene_flags
from app.engine.clerk.inventory_reconcile import reconcile_inventory_clerk_into_context
from app.engine.clerk.item_transfers import reconcile_validated_item_transfers
from app.engine.world_clock import (
    advance_world_timestamp,
    parse_world_timestamp,
    resolve_bounded_turn_elapsed_minutes,
    resolve_turn_timestamp,
)
from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY
from app.schemas.turn import PropClaim, WorldStateSnapshot
from app.schemas.world import LocationProp


def _advance_clock_and_scene_flags(ctx: ClerkTurnContext) -> list[str]:
    world_delta = ctx.world_delta
    locked_wait = (
        ctx.completed_turn.pre_turn.locked_elapsed_minutes
        if ctx.is_narrator_turn
        else None
    )
    if locked_wait is not None and locked_wait > 0:
        turn_elapsed = min(
            max(int(locked_wait), ctx.min_travel_minutes),
            MAX_TURN_ELAPSED_MINUTES_SANITY,
        )
        if parse_world_timestamp(ctx.current_timestamp) is not None:
            new_timestamp = advance_world_timestamp(ctx.current_timestamp, turn_elapsed)
        else:
            clerk_explicit = (world_delta.new_world_timestamp or "").strip()
            new_timestamp = (
                clerk_explicit
                if clerk_explicit
                else advance_world_timestamp(ctx.current_timestamp, turn_elapsed)
            )
        is_static_describe = False
    else:
        requested_elapsed_minutes = max(
            int(world_delta.elapsed_minutes), ctx.min_travel_minutes
        )
        new_timestamp = resolve_turn_timestamp(
            ctx.current_timestamp,
            requested_elapsed_minutes,
            world_delta.new_world_timestamp,
        )
        is_static_describe = (
            ctx.is_narrator_turn
            and ctx.completed_turn.user_message.strip().lower().startswith("[describe")
            and not world_delta.new_world_timestamp
        )
        turn_elapsed = (
            0
            if is_static_describe
            else resolve_bounded_turn_elapsed_minutes(
                prev_timestamp=ctx.current_timestamp,
                new_timestamp=new_timestamp,
                clerk_elapsed_minutes=requested_elapsed_minutes,
                raw_turn_text=f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}",
            )
        )
        if not is_static_describe and turn_elapsed < ctx.min_travel_minutes:
            turn_elapsed = ctx.min_travel_minutes
            new_timestamp = advance_world_timestamp(ctx.current_timestamp, turn_elapsed)

    ctx.is_static_describe = is_static_describe
    ctx.turn_elapsed = turn_elapsed
    ctx.new_timestamp = new_timestamp
    ctx.new_campaign_elapsed = ctx.prior_elapsed + turn_elapsed

    location_changed = ctx.new_location_id != ctx.active_location.id
    ctx.location_changed = location_changed
    if location_changed:
        try:
            new_loc_name = ctx.repo.get_location(ctx.new_location_id).name
        except Exception:
            new_loc_name = ""
        return [f"At {new_loc_name}"] if new_loc_name else []

    eff_max_flags = (
        ctx.max_scene_flags
        if ctx.max_scene_flags is not None
        else getattr(settings.memory_config, "max_scene_flags", 10)
    )
    return merge_scene_flags(
        ctx.completed_turn.world_snapshot.scene_flags,
        world_delta.scene_flags_updated,
        world_delta.scene_flags_removed,
        max_flags=eff_max_flags,
    )


def _resolve_first_visits(ctx: ClerkTurnContext) -> tuple[list[str], list[str]]:
    prev_visited = list(ctx.completed_turn.world_snapshot.visited_location_ids or [])
    prev_visited_containers = list(
        ctx.completed_turn.world_snapshot.visited_container_ids or []
    )
    merged_visited_containers = list(prev_visited_containers)
    ctx.first_visit_cards = []
    ctx.first_visit_media = []
    ctx.world_rec = None

    try:
        camp_rec = ctx.repo.get_campaign(ctx.campaign_id)
        world_rec = ctx.repo.get_world(
            ctx.world_id, valid_turn_ids=ctx.valid_turn_ids, campaign_id=ctx.campaign_id
        )
        ctx.world_rec = world_rec
        target_loc_obj = next(
            (loc for loc in world_rec.locations if loc.id == ctx.new_location_id),
            None,
        )
        if target_loc_obj is None:
            target_loc_obj = ctx.repo.get_location(ctx.new_location_id)
        cards, media, merged_visited, merged_visited_containers = (
            build_first_visit_arrival_bundle(
                target_location=target_loc_obj,
                containers=world_rec.containers,
                locations=world_rec.locations,
                prev_visited_locations=prev_visited,
                prev_visited_containers=prev_visited_containers,
                describe_on_first_visit=camp_rec.world_settings.describe_on_first_visit,
                emit_media=camp_rec.world_settings.describe_on_first_visit,
                extra_visited_location_ids=list(
                    dict.fromkeys(
                        [
                            *(
                                [ctx.completed_turn.world_snapshot.active_location_id]
                                if ctx.completed_turn.world_snapshot.active_location_id
                                else []
                            ),
                            *ctx.traversed_location_ids,
                        ]
                    )
                ),
            )
        )
        ctx.first_visit_cards = cards
        ctx.first_visit_media = media
        return merged_visited, merged_visited_containers
    except Exception:
        merged_visited = list(
            dict.fromkeys(
                [
                    *prev_visited,
                    *(
                        [ctx.completed_turn.world_snapshot.active_location_id]
                        if ctx.completed_turn.world_snapshot.active_location_id
                        else []
                    ),
                    *([ctx.new_location_id] if ctx.new_location_id else []),
                ]
            )
        )
        return merged_visited, merged_visited_containers


def _reconcile_secret_and_edge_reveals(ctx: ClerkTurnContext) -> tuple[list[str], list[str]]:
    newly_revealed_ids: list[str] = []
    for raw_sid in ctx.world_delta.revealed_secret_lore_ids or []:
        matched = ctx.candidate_secret_map.get(str(raw_sid).strip())
        if matched is not None:
            canon_id = matched.origin_lore_id or matched.id
            if canon_id not in ctx.prior_revealed_set and canon_id not in newly_revealed_ids:
                newly_revealed_ids.append(canon_id)
    ctx.newly_revealed_ids = newly_revealed_ids
    merged_revealed_lore_ids = list(
        dict.fromkeys([*ctx.prior_revealed_ids, *newly_revealed_ids])
    )

    prior_revealed_edge_ids = [
        *(
            ctx.prior_branch_turns[-1].world_snapshot.revealed_edge_ids
            if ctx.prior_branch_turns
            else []
        ),
        *(ctx.completed_turn.world_snapshot.revealed_edge_ids or []),
    ]
    discovered_edge_pair_ids: list[str] = []
    if ctx.newly_discovered_edge_ids:
        discovered_dest_ids = {
            n.destination.id
            for n in ctx.neighbors
            if n.edge_id in ctx.newly_discovered_edge_ids
        }
        discovered_edge_pair_ids.extend(sorted(ctx.newly_discovered_edge_ids))
        try:
            world_edges_ref = (
                ctx.world_rec.edges
                if ctx.world_rec is not None
                else (
                    ctx.world_for_secrets.edges
                    if ctx.world_for_secrets is not None
                    else ctx.repo.get_world(
                        ctx.world_id,
                        valid_turn_ids=ctx.valid_turn_ids,
                        campaign_id=ctx.campaign_id,
                    ).edges
                )
            )
            for edge in world_edges_ref:
                if edge.id in ctx.newly_discovered_edge_ids or (
                    edge.from_location_id in discovered_dest_ids
                    and edge.to_location_id == ctx.active_location.id
                    and edge.is_secret
                ):
                    discovered_edge_pair_ids.append(edge.id)
        except Exception:
            pass
    merged_revealed_edge_ids = list(
        dict.fromkeys([*prior_revealed_edge_ids, *discovered_edge_pair_ids])
    )
    return merged_revealed_lore_ids, merged_revealed_edge_ids


def _reconcile_claimed_props(ctx: ClerkTurnContext) -> list[str]:
    eff_pov = ctx.effective_pov_actor_id()
    valid_holder_ids = {"player"} | {c.id for c in ctx.scene_characters}
    if eff_pov:
        valid_holder_ids.add(eff_pov)
    validated_claimed_props: list[PropClaim] = []
    seen_claimed_prop_ids: set[str] = set()
    if not ctx.is_narrator_turn and ctx.visible_prop_by_id:
        for raw_claim in ctx.world_delta.claimed_props or []:
            pid = (raw_claim.prop_id or "").strip()
            hid = (raw_claim.holder_id or "").strip()
            if (
                pid in ctx.visible_prop_by_id
                and hid in valid_holder_ids
                and pid not in seen_claimed_prop_ids
            ):
                seen_claimed_prop_ids.add(pid)
                norm_hid = "player" if (eff_pov and hid == eff_pov) else hid
                validated_claimed_props.append(PropClaim(prop_id=pid, holder_id=norm_hid))

    claimed_props_by_holder: dict[str, list[LocationProp]] = {}
    for claim in validated_claimed_props:
        prop_obj = ctx.visible_prop_by_id[claim.prop_id]
        claimed_props_by_holder.setdefault(claim.holder_id, []).append(prop_obj)

    if claimed_props_by_holder and ctx.char_deltas:
        all_claimed_names = [
            ctx.visible_prop_by_id[c.prop_id].name for c in validated_claimed_props
        ]
        for cid, c_delta in list(ctx.char_deltas.items()):
            filtered_obtained = [
                it
                for it in (c_delta.items_obtained or [])
                if not any(
                    item_names_match_word_bounded(it, cname) for cname in all_claimed_names
                )
            ]
            filtered_equipped = [
                it
                for it in (c_delta.items_equipped or [])
                if not any(
                    item_names_match_word_bounded(it, cname) for cname in all_claimed_names
                )
            ]
            if (
                len(filtered_obtained) != len(c_delta.items_obtained or [])
                or len(filtered_equipped) != len(c_delta.items_equipped or [])
            ):
                ctx.char_deltas[cid] = c_delta.model_copy(
                    update={
                        "items_obtained": filtered_obtained,
                        "items_equipped": filtered_equipped,
                    }
                )

    ctx.validated_claimed_props = validated_claimed_props
    ctx.claimed_props_by_holder = claimed_props_by_holder
    return list(
        dict.fromkeys(
            [
                *(ctx.completed_turn.world_snapshot.claimed_prop_ids or []),
                *(c.prop_id for c in validated_claimed_props),
            ]
        )
    )


def resolve_clock_reveals_and_props(ctx: ClerkTurnContext) -> None:
    """Advance clock, resolve first-visit cards, reconcile secret/edge reveals and prop claims."""
    merged_flags = _advance_clock_and_scene_flags(ctx)
    merged_visited, merged_visited_containers = _resolve_first_visits(ctx)
    merged_revealed_lore_ids, merged_revealed_edge_ids = _reconcile_secret_and_edge_reveals(
        ctx
    )
    if ctx.inventory_clerk_ran:
        reconcile_inventory_clerk_into_context(ctx)
        merged_claimed_prop_ids = list(
            dict.fromkeys(
                [
                    *(ctx.completed_turn.world_snapshot.claimed_prop_ids or []),
                    *(c.prop_id for c in ctx.validated_claimed_props),
                ]
            )
        )
    else:
        merged_claimed_prop_ids = _reconcile_claimed_props(ctx)
        reconcile_validated_item_transfers(ctx)

    snap = ctx.completed_turn.world_snapshot
    prior_edge_block_overrides = (
        dict(ctx.prior_branch_turns[-1].world_snapshot.edge_block_overrides or {})
        if ctx.prior_branch_turns
        else dict(snap.edge_block_overrides or {})
    )
    ctx.updated_world_snapshot = WorldStateSnapshot(
        turn_id=ctx.completed_turn.id,
        world_timestamp=ctx.new_timestamp,
        campaign_elapsed_minutes=ctx.new_campaign_elapsed,
        active_location_id=ctx.new_location_id,
        scene_flags=merged_flags,
        visited_location_ids=merged_visited,
        visited_container_ids=merged_visited_containers,
        revealed_lore_ids=merged_revealed_lore_ids,
        revealed_edge_ids=merged_revealed_edge_ids,
        edge_block_overrides=prior_edge_block_overrides,
        revealed_prop_ids=list(snap.revealed_prop_ids or []),
        claimed_prop_ids=merged_claimed_prop_ids,
        spawned_props=list(snap.spawned_props or []),
        location_search_last_turn_depth=dict(snap.location_search_last_turn_depth or {}),
        auto_spawned_prop_location_ids=list(snap.auto_spawned_prop_location_ids or []),
        parties=list(snap.parties or []),
    )
