"""Stage 4A.5 player custody settlement, Clerk candidate context, and spatial access mutations."""

from __future__ import annotations

from collections.abc import Sequence
import itertools
import logging
from typing import Any

from app.engine.clerk.context import ClerkTurnContext
from app.engine.spatial_access import (
    format_exit_access_tag,
    resolve_actor_edge_access,
    resolve_effective_edge_blocked,
    resolve_player_access_inputs,
)
from app.schemas.character import (
    CharacterStateSnapshot,
    ItemInstance,
    normalize_item_key,
)
from app.schemas.party import MovementPlan
from app.schemas.persona import PersonaItemInstance, PersonaTurnStateSnapshot
from app.schemas.physical import (
    is_physical_state_established,
    normalize_physical_stance,
    resolve_post_turn_physical_state,
    sanitize_physical_context,
)
from app.schemas.spatial_links import (
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
    directed_edge_key,
)
from app.schemas.turn import ResolvedSpatialAccessMutation, SpatialAccessMutationSpec
from app.schemas.world import LocationEdge, LocationProp
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

_MAX_SPATIAL_MUTATIONS_PER_TURN = 16


def _collect_revealed_edge_ids(ctx: ClerkTurnContext) -> set[str]:
    prior_turns = ctx.prior_branch_turns
    return {
        *(prior_turns[-1].world_snapshot.revealed_edge_ids if prior_turns else []),
        *(ctx.completed_turn.world_snapshot.revealed_edge_ids or []),
        *(
            ctx.updated_world_snapshot.revealed_edge_ids
            if ctx.updated_world_snapshot is not None
            else []
        ),
        *(ctx.newly_discovered_edge_ids or ()),
    }


def _is_edge_visible(
    edge: LocationEdge,
    *,
    gm_unlocked: bool,
    revealed_edge_ids: set[str],
) -> bool:
    return (not edge.is_secret) or gm_unlocked or (edge.id in revealed_edge_ids)


def build_spatial_access_candidates_prompt_block(
    ctx: ClerkTurnContext,
    *,
    visible_props: Sequence[LocationProp],
) -> str:
    """Render spoiler-filtered candidate blocked/unlocked exits, participants, and tracked keys."""
    if ctx.completed_turn.user_message.strip().lower().startswith("[describe") or not ctx.neighbors:
        return ""

    world = ctx.world_for_secrets
    revealed_edge_ids = _collect_revealed_edge_ids(ctx)
    edges_by_pair: dict[tuple[str, str], list[LocationEdge]] = {}
    if world is not None:
        for edge in world.edges:
            edges_by_pair.setdefault((edge.from_location_id, edge.to_location_id), []).append(edge)

    ws = ctx.completed_turn.world_snapshot
    overrides = ws.edge_block_overrides or {}
    parties = ws.parties or ()
    eff_pov = ctx.effective_pov_actor_id()
    player_items, player_bypass, escort_items, escort_bypass = resolve_player_access_inputs(
        ctx.current_player_state,
        ctx.persona_snapshot,
        parties,
        ctx.prev_states_by_char,
        active_location_id=ctx.active_location.id,
        player_actor_id=eff_pov,
        persona_character_id=ctx.persona_character_id,
    )

    candidate_lines: list[str] = []
    for n in ctx.neighbors:
        out_res = resolve_actor_edge_access(
            ctx.active_location.id,
            n.destination.id,
            base_is_blocked=n.is_blocked,
            edge_block_overrides=overrides,
            actor_items=player_items,
            actor_bypass_links=player_bypass,
            escort_items=escort_items,
            escort_bypass_links=escort_bypass,
        )
        visible_recips = [
            e
            for e in edges_by_pair.get((n.destination.id, ctx.active_location.id), ())
            if _is_edge_visible(
                e,
                gm_unlocked=ctx.gm_unlocked_spatial,
                revealed_edge_ids=revealed_edge_ids,
            )
        ]
        recip_visible = bool(visible_recips)
        recip_key_exists = directed_edge_key(n.destination.id, ctx.active_location.id) in overrides
        out_key_exists = directed_edge_key(ctx.active_location.id, n.destination.id) in overrides
        recip_any_base_blocked = any(bool(e.is_blocked) for e in visible_recips)
        recip_eff_blocked = (
            any(
                resolve_effective_edge_blocked(
                    n.destination.id,
                    ctx.active_location.id,
                    e.is_blocked,
                    overrides,
                )
                for e in visible_recips
            )
            if recip_visible
            else False
        )
        include_link = (
            n.is_blocked
            or out_res.status != "open"
            or out_key_exists
            or (recip_visible and (recip_any_base_blocked or recip_eff_blocked or recip_key_exists))
        )
        if not include_link:
            continue
        out_tag = format_exit_access_tag(out_res) or "OPEN"
        recip_note = ""
        if recip_visible:
            recip_note = f"; reverse={ 'BLOCKED' if recip_eff_blocked else 'OPEN' }"
        candidate_lines.append(
            f"- from='{ctx.active_location.id}' ({ctx.active_location.name}) -> "
            f"to='{n.destination.id}' ({n.destination.name}) [status={out_tag}{recip_note}]"
        )

    if not candidate_lines:
        return ""

    actor_ids = [f"'player' ({ctx.eff_persona_name or 'Player'})"] + [
        f"'{c.id}' ({c.name})" for c in ctx.scene_characters
    ]
    item_hints: list[str] = []
    if not ctx.is_narrator_turn:
        for it in player_items:
            item_hints.append(f"item_id='{it.id}': {it.name} (holder='player')")
        for c in ctx.scene_characters:
            st = ctx.prev_states_by_char.get(c.id)
            c_items = [*st.equipped, *st.inventory] if st is not None else [*c.equipped, *c.inventory]
            for it in c_items:
                if getattr(it, "is_secret", False) or "secret" in (it.flags or ()):
                    continue
                item_hints.append(f"item_id='{it.id}': {it.name} (holder='{c.id}')")
        for prop in visible_props:
            item_hints.append(f"item_id='{prop.id}': {prop.name} (room prop if claimed)")

    items_line = (
        "\nTrackable Key/Pass Item IDs:\n" + "\n".join(f"  - {h}" for h in item_hints[:24])
        if item_hints
        else ""
    )
    return (
        "\nSpatial Access Candidates (adjacent blocked/overridden links):\n"
        + "\n".join(candidate_lines)
        + f"\nValid Access Actor IDs: {', '.join(actor_ids)}"
        + items_line
        + "\n"
    )


def _hydrate_pov_player_state(
    ctx: ClerkTurnContext,
    resolved_player_stance: str,
    resolved_player_context: str,
) -> None:
    if ctx.current_player_state is None and ctx.prior_branch_turns and ctx.is_persona_pov():
        get_pts = getattr(ctx.repo, "get_campaign_persona_turn_state", None)
        if callable(get_pts):
            prior_state = get_pts(ctx.prior_branch_turns[-1].id)
            if isinstance(prior_state, PersonaTurnStateSnapshot):
                ctx.current_player_state = prior_state

    if ctx.current_player_state is not None:
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "physical_stance": resolved_player_stance,
                "physical_context": resolved_player_context,
                "player_bypass_blocked_links": _dedupe_schema_link_overrides(
                    list(ctx.current_player_state.player_bypass_blocked_links)
                ),
            }
        )
        return

    eff_pov = ctx.effective_pov_actor_id()
    pov_prev_st = ctx.prev_states_by_char.get(eff_pov) or (ctx.prior_branch_turns[-1].character_states.get(eff_pov) if ctx.prior_branch_turns else None) if eff_pov else None
    pov_char = next((c for c in ctx.known_participants if c.id == eff_pov), None) if eff_pov else None
    if pov_char is None and eff_pov and ctx.character is not None and ctx.character.id == eff_pov:
        pov_char = ctx.character
    if pov_char is None and eff_pov and callable(get_char_fn := getattr(ctx.repo, "get_character", None)):
        try:
            pov_char = get_char_fn(eff_pov, campaign_id=ctx.campaign_id, valid_turn_ids=ctx.valid_turn_ids)
        except Exception:
            pov_char = None
    if (not ctx.is_persona_pov() or ctx.persona_snapshot is None) and (pov_prev_st is not None or pov_char is not None):
        src_eq = pov_prev_st.equipped if pov_prev_st is not None else (pov_char.equipped if pov_char else [])
        src_inv = pov_prev_st.inventory if pov_prev_st is not None else (pov_char.inventory if pov_char else [])
        src_bypass = list(pov_prev_st.bypass_blocked_links) if pov_prev_st is not None else []
        ctx.current_player_state = PersonaTurnStateSnapshot(
            turn_id=ctx.completed_turn.id,
            equipped=[PersonaItemInstance.model_validate(it.model_dump()) for it in src_eq],
            inventory=[PersonaItemInstance.model_validate(it.model_dump()) for it in src_inv],
            physical_stance=resolved_player_stance,
            physical_context=resolved_player_context,
            player_bypass_blocked_links=src_bypass,
        )
    else:
        ctx.current_player_state = PersonaTurnStateSnapshot(
            turn_id=ctx.completed_turn.id,
            equipped=list(ctx.persona_snapshot.equipped) if ctx.persona_snapshot else [],
            inventory=list(ctx.persona_snapshot.inventory) if ctx.persona_snapshot else [],
            physical_stance=resolved_player_stance,
            physical_context=resolved_player_context,
            player_bypass_blocked_links=[],
        )


def settle_player_post_turn_state(
    ctx: ClerkTurnContext,
) -> tuple[str, str, list[PersonaItemInstance], set[str] | None]:
    """Settle player physical stance, custody transfers, and claimed prop `unlocks_links`."""
    if ctx.player_state_settled:
        return (
            ctx.resolved_player_stance,
            ctx.resolved_player_context,
            ctx.claimed_player_items,
            ctx.removed_player_item_ids,
        )

    if ctx.is_static_describe:
        resolved_player_stance = ctx.prev_player_stance
        resolved_player_context = ctx.prev_player_context
        player_reset_reason = None
    else:
        raw_player_stance = normalize_physical_stance(ctx.world_delta.player_physical_stance)
        raw_player_ctx = sanitize_physical_context(ctx.world_delta.player_physical_context)
        if (
            raw_player_stance == "unspecified"
            and not raw_player_ctx
            and is_physical_state_established(ctx.prev_player_stance, ctx.prev_player_context)
        ):
            raw_player_stance = ctx.prev_player_stance
            raw_player_ctx = ctx.prev_player_context
        resolved_player_stance, resolved_player_context, player_reset_reason = (
            resolve_post_turn_physical_state(
                ctx.prev_player_stance,
                ctx.prev_player_context,
                raw_player_stance,
                raw_player_ctx,
                location_changed=ctx.location_changed,
                time_elapsed_minutes=ctx.turn_elapsed,
            )
        )
    if player_reset_reason is not None:
        ctx.physical_reset_reasons[ctx.effective_pov_actor_id() or "user"] = player_reset_reason

    _hydrate_pov_player_state(ctx, resolved_player_stance, resolved_player_context)

    added_player_items: list[PersonaItemInstance] = []
    removed_player_item_ids: set[str] = set()
    if not ctx.is_narrator_turn and not ctx.is_static_describe:
        out_ids = ctx.transferred_out_ids_by_holder.get("player", set())
        if out_ids:
            removed_player_item_ids = set(out_ids)
            next_eq = [
                it
                for it in ctx.current_player_state.equipped
                if "permanent" in it.flags or it.id not in out_ids
            ]
            next_inv = [
                it
                for it in ctx.current_player_state.inventory
                if "permanent" in it.flags or it.id not in out_ids
            ]
            ctx.current_player_state = ctx.current_player_state.model_copy(
                update={"equipped": next_eq, "inventory": next_inv}
            )

        for raw_transferred in ctx.transferred_in_items_by_holder.get("player", []):
            if isinstance(raw_transferred, PersonaItemInstance):
                added_player_items.append(raw_transferred)

    for claimed_prop in ctx.claimed_props_by_holder.get("player", []):
        added_player_items.append(
            PersonaItemInstance(
                id=claimed_prop.id, name=claimed_prop.name, note=claimed_prop.note,
                directives=getattr(claimed_prop, "directives", "") or "",
                flags=list(claimed_prop.flags),
                lore_id=claimed_prop.lore_id,
                is_secret=False,
                trigger_keywords=[claimed_prop.name.lower()],
                unlocks_links=[ov.model_copy() for ov in claimed_prop.unlocks_links],
            )
        )

    if added_player_items:
        next_player_inv = list(ctx.current_player_state.inventory)
        for added_inst in added_player_items:
            added_key = normalize_item_key(added_inst.name)
            if all(
                it.id != added_inst.id and normalize_item_key(it.name) != added_key
                for it in [*ctx.current_player_state.equipped, *next_player_inv]
            ):
                next_player_inv.append(added_inst)
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"inventory": next_player_inv}
        )

    ctx.player_state_settled = True
    ctx.resolved_player_stance = resolved_player_stance
    ctx.resolved_player_context = resolved_player_context
    ctx.claimed_player_items = added_player_items
    ctx.removed_player_item_ids = removed_player_item_ids or None
    return (
        resolved_player_stance,
        resolved_player_context,
        added_player_items,
        ctx.removed_player_item_ids,
    )


def _grant_link_override(
    existing: Sequence[MovementLinkOverride],
    override: MovementLinkOverride,
    *,
    cap: int = 64,
) -> list[MovementLinkOverride]:
    return _dedupe_schema_link_overrides([*existing, override])[:cap]


def _revoke_link_override(
    existing: Sequence[MovementLinkOverride],
    from_location_id: str,
    to_location_id: str,
    *,
    bidirectional: bool,
) -> list[MovementLinkOverride]:
    out: list[MovementLinkOverride] = []
    for ov in existing:
        same_dir = ov.from_location_id == from_location_id and ov.to_location_id == to_location_id
        rev_dir = ov.from_location_id == to_location_id and ov.to_location_id == from_location_id
        if bidirectional:
            if same_dir or rev_dir:
                continue
            out.append(ov)
            continue
        if same_dir:
            if ov.bidirectional:
                out.append(
                    MovementLinkOverride(
                        from_location_id=to_location_id,
                        to_location_id=from_location_id,
                        bidirectional=False,
                    )
                )
            continue
        if rev_dir and ov.bidirectional:
            out.append(
                MovementLinkOverride(
                    from_location_id=to_location_id,
                    to_location_id=from_location_id,
                    bidirectional=False,
                )
            )
            continue
        out.append(ov)
    return _dedupe_schema_link_overrides(out)


def _resolve_world_for_spatial_mutations(ctx: ClerkTurnContext):
    if ctx.world_rec is not None:
        return ctx.world_rec
    if ctx.world_for_secrets is not None:
        return ctx.world_for_secrets
    get_world_fn = getattr(ctx.repo, "get_world", None)
    if callable(get_world_fn):
        try:
            return get_world_fn(
                ctx.world_id,
                valid_turn_ids=ctx.valid_turn_ids,
                campaign_id=ctx.campaign_id,
            )
        except Exception:
            return None
    return None


def _collect_visible_allowed_edge_pairs(
    ctx: ClerkTurnContext,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Return `(allowed_pairs, visible_reciprocal_pairs)` bounded by visible/traversed non-secret links."""
    world = _resolve_world_for_spatial_mutations(ctx)
    revealed_edge_ids = _collect_revealed_edge_ids(ctx)
    edges_by_pair: dict[tuple[str, str], list[LocationEdge]] = {}
    if world is not None:
        for edge in world.edges:
            edges_by_pair.setdefault((edge.from_location_id, edge.to_location_id), []).append(edge)

    def _pair_is_secret_blocked(a: str, b: str) -> bool:
        pair_edges = edges_by_pair.get((a, b))
        if not pair_edges:
            return False
        return not any(
            _is_edge_visible(
                e,
                gm_unlocked=ctx.gm_unlocked_spatial,
                revealed_edge_ids=revealed_edge_ids,
            )
            for e in pair_edges
        )

    allowed_pairs: set[tuple[str, str]] = set()
    reciprocal_pairs: set[tuple[str, str]] = set()

    for n in ctx.neighbors:
        out_pair = (ctx.active_location.id, n.destination.id)
        if not _pair_is_secret_blocked(*out_pair):
            allowed_pairs.add(out_pair)
        rev_pair = (n.destination.id, ctx.active_location.id)
        if world is None:
            allowed_pairs.add(rev_pair)
            reciprocal_pairs.add(rev_pair)
        else:
            rev_edges = edges_by_pair.get(rev_pair) or []
            if any(
                _is_edge_visible(
                    e,
                    gm_unlocked=ctx.gm_unlocked_spatial,
                    revealed_edge_ids=revealed_edge_ids,
                )
                for e in rev_edges
            ):
                allowed_pairs.add(rev_pair)
                reciprocal_pairs.add(rev_pair)

    if ctx.location_changed:
        path_nodes = [ctx.active_location.id]
        for tid in ctx.traversed_location_ids:
            if tid and tid != path_nodes[-1]:
                path_nodes.append(tid)
        if ctx.new_location_id and ctx.new_location_id != path_nodes[-1]:
            path_nodes.append(ctx.new_location_id)
        for prev_loc, next_loc in itertools.pairwise(path_nodes):
            if not _pair_is_secret_blocked(prev_loc, next_loc):
                allowed_pairs.add((prev_loc, next_loc))
            if world is None or (
                edges_by_pair.get((next_loc, prev_loc))
                and not _pair_is_secret_blocked(next_loc, prev_loc)
            ):
                allowed_pairs.add((next_loc, prev_loc))
                reciprocal_pairs.add((next_loc, prev_loc))

    return allowed_pairs, reciprocal_pairs


def _collect_allowed_participant_ids(ctx: ClerkTurnContext) -> tuple[set[str], list[str]]:
    npc_ids: list[str] = []
    seen: set[str] = set()
    for c in ctx.scene_characters:
        if c.id not in seen:
            seen.add(c.id)
            npc_ids.append(c.id)
    eligible_locs = {ctx.active_location.id}
    if ctx.new_location_id:
        eligible_locs.add(ctx.new_location_id)
    for c in ctx.known_participants:
        if c.id in seen:
            continue
        st = ctx.updated_states_by_char.get(c.id) or ctx.prev_states_by_char.get(c.id)
        if st is not None and st.current_location_id in eligible_locs:
            seen.add(c.id)
            npc_ids.append(c.id)
    return {"player", *npc_ids}, npc_ids


def _apply_world_lock_mutation(
    ctx: ClerkTurnContext,
    spec: SpatialAccessMutationSpec,
    *,
    allowed_pairs: set[tuple[str, str]],
    reciprocal_pairs: set[tuple[str, str]],
) -> ResolvedSpatialAccessMutation:
    a, b = spec.from_location_id, spec.to_location_id
    lock_val = spec.kind == "world_relocked"
    overrides = dict(ctx.updated_world_snapshot.edge_block_overrides or {})
    overrides[directed_edge_key(a, b)] = lock_val
    applied_bidir = False
    if spec.bidirectional and ((b, a) in reciprocal_pairs or (b, a) in allowed_pairs):
        overrides[directed_edge_key(b, a)] = lock_val
        applied_bidir = True
    ctx.updated_world_snapshot = ctx.updated_world_snapshot.model_copy(
        update={"edge_block_overrides": overrides}
    )
    return ResolvedSpatialAccessMutation(
        kind=spec.kind,
        from_location_id=a,
        to_location_id=b,
        bidirectional=applied_bidir,
        reason=spec.reason,
    )


def _apply_actor_access_mutation(
    ctx: ClerkTurnContext,
    spec: SpatialAccessMutationSpec,
    *,
    allowed_actor_ids: set[str],
) -> ResolvedSpatialAccessMutation | None:
    raw_actor = (spec.actor_id or "").strip()
    eff_pov = ctx.effective_pov_actor_id()
    actor_id = (
        "player"
        if (raw_actor.lower() in ("player", "user") or (eff_pov and raw_actor == eff_pov))
        else raw_actor
    )
    if not actor_id or actor_id not in allowed_actor_ids:
        logger.warning(
            "Ignored spatial access mutation for ineligible actor_id='%s'",
            sanitize_log_value(raw_actor),
        )
        return None
    a, b = spec.from_location_id, spec.to_location_id
    is_grant = spec.kind == "actor_access_granted"
    override = MovementLinkOverride(
        from_location_id=a,
        to_location_id=b,
        bidirectional=bool(spec.bidirectional),
    )

    if actor_id == "player":
        if ctx.current_player_state is None:
            settle_player_post_turn_state(ctx)
        assert ctx.current_player_state is not None
        existing = list(ctx.current_player_state.player_bypass_blocked_links)
        next_links = (
            _grant_link_override(existing, override, cap=64)
            if is_grant
            else _revoke_link_override(existing, a, b, bidirectional=bool(spec.bidirectional))
        )
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"player_bypass_blocked_links": next_links}
        )
    else:
        st = (
            ctx.updated_states_by_char.get(actor_id)
            or ctx.prev_states_by_char.get(actor_id)
            or (ctx.completed_turn.character_states or {}).get(actor_id)
        )
        if st is None:
            return None
        plan = st.movement_plan
        if is_grant:
            if plan is None:
                next_plan = MovementPlan(
                    mode="manual",
                    status="arrived",
                    route_stops=[],
                    bypass_blocked_links=[override],
                )
            else:
                next_links = _grant_link_override(plan.bypass_blocked_links, override, cap=64)
                next_plan = plan.model_copy(update={"bypass_blocked_links": next_links})
        else:
            if plan is None:
                next_plan = None
            else:
                next_links = _revoke_link_override(
                    plan.bypass_blocked_links,
                    a,
                    b,
                    bidirectional=bool(spec.bidirectional),
                )
                next_plan = plan.model_copy(update={"bypass_blocked_links": next_links})
        ctx.updated_states_by_char[actor_id] = st.model_copy(
            update={"movement_plan": next_plan}
        )
        if actor_id in ctx.phase5_char_plans:
            ctx.phase5_char_plans[actor_id] = next_plan

    return ResolvedSpatialAccessMutation(
        kind=spec.kind,
        from_location_id=a,
        to_location_id=b,
        bidirectional=bool(spec.bidirectional),
        actor_id=actor_id,
        reason=spec.reason,
    )


def _bind_item_list_override(
    items: Sequence[ItemInstance] | Sequence[PersonaItemInstance],
    item_id: str,
    override: MovementLinkOverride,
) -> tuple[bool, list[Any], str | None]:
    updated_list: list[Any] = []
    matched_name: str | None = None
    matched = False
    for it in items:
        if not matched and it.id == item_id:
            next_links = _grant_link_override(it.unlocks_links, override, cap=32)
            updated_list.append(it.model_copy(update={"unlocks_links": next_links}))
            matched = True
            matched_name = it.name
        else:
            updated_list.append(it)
    return matched, updated_list, matched_name


def _try_bind_player_item(
    ctx: ClerkTurnContext,
    item_id: str,
    override: MovementLinkOverride,
) -> tuple[bool, str | None]:
    if ctx.current_player_state is None:
        return False, None
    matched_eq, next_eq, name_eq = _bind_item_list_override(
        ctx.current_player_state.equipped, item_id, override
    )
    if matched_eq:
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"equipped": next_eq}
        )
        return True, name_eq
    matched_inv, next_inv, name_inv = _bind_item_list_override(
        ctx.current_player_state.inventory, item_id, override
    )
    if matched_inv:
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"inventory": next_inv}
        )
        _, next_claimed, _ = _bind_item_list_override(
            ctx.claimed_player_items, item_id, override
        )
        ctx.claimed_player_items = next_claimed
        return True, name_inv
    return False, None


def _try_bind_npc_item(
    ctx: ClerkTurnContext,
    npc_id: str,
    item_id: str,
    override: MovementLinkOverride,
) -> tuple[bool, str | None]:
    st: CharacterStateSnapshot | None = (
        ctx.updated_states_by_char.get(npc_id)
        or ctx.prev_states_by_char.get(npc_id)
        or (ctx.completed_turn.character_states or {}).get(npc_id)
    )
    if st is None:
        return False, None
    matched_eq, next_eq, name_eq = _bind_item_list_override(st.equipped, item_id, override)
    if matched_eq:
        ctx.updated_states_by_char[npc_id] = st.model_copy(update={"equipped": next_eq})
        return True, name_eq
    matched_inv, next_inv, name_inv = _bind_item_list_override(st.inventory, item_id, override)
    if matched_inv:
        ctx.updated_states_by_char[npc_id] = st.model_copy(update={"inventory": next_inv})
        return True, name_inv
    return False, None


def _apply_bind_item_key_mutation(
    ctx: ClerkTurnContext,
    spec: SpatialAccessMutationSpec,
    *,
    eligible_npc_ids: list[str],
) -> ResolvedSpatialAccessMutation | None:
    item_id = (spec.item_id or "").strip()
    if not item_id:
        return None
    override = MovementLinkOverride(
        from_location_id=spec.from_location_id,
        to_location_id=spec.to_location_id,
        bidirectional=bool(spec.bidirectional),
    )
    raw_actor = (spec.actor_id or "").strip()
    eff_pov = ctx.effective_pov_actor_id()
    preferred_actor = (
        "player"
        if (raw_actor.lower() in ("player", "user") or (eff_pov and raw_actor == eff_pov))
        else raw_actor
    )

    search_order: list[str] = []
    if preferred_actor == "player" or not preferred_actor:
        search_order.append("player")
    if preferred_actor and preferred_actor in eligible_npc_ids:
        search_order.append(preferred_actor)
    if "player" not in search_order:
        search_order.append("player")
    for cid in eligible_npc_ids:
        if cid not in search_order:
            search_order.append(cid)

    for holder_id in search_order:
        if holder_id == "player":
            bound, item_name = _try_bind_player_item(ctx, item_id, override)
        else:
            bound, item_name = _try_bind_npc_item(ctx, holder_id, item_id, override)
        if bound:
            return ResolvedSpatialAccessMutation(
                kind="bind_item_key",
                from_location_id=spec.from_location_id,
                to_location_id=spec.to_location_id,
                bidirectional=bool(spec.bidirectional),
                actor_id=holder_id,
                item_id=item_id,
                item_name=item_name,
                reason=spec.reason,
            )

    logger.warning(
        "Ignored bind_item_key mutation for unheld item_id='%s'",
        sanitize_log_value(item_id),
    )
    return None


def apply_spatial_access_mutations(ctx: ClerkTurnContext) -> None:
    """Validate and apply Clerk `spatial_access_mutations` against settled turn inventories and snapshots."""
    ctx.spatial_access_changes = []
    if ctx.is_static_describe:
        return
    raw_specs = getattr(ctx.world_delta, "spatial_access_mutations", None) or []
    if not raw_specs:
        return

    allowed_pairs, reciprocal_pairs = _collect_visible_allowed_edge_pairs(ctx)
    if not allowed_pairs:
        return
    allowed_actor_ids, eligible_npc_ids = _collect_allowed_participant_ids(ctx)

    resolved: list[ResolvedSpatialAccessMutation] = []
    for spec in list(raw_specs)[:_MAX_SPATIAL_MUTATIONS_PER_TURN]:
        a = (spec.from_location_id or "").strip()
        b = (spec.to_location_id or "").strip()
        if not a or not b or a == b or (a, b) not in allowed_pairs:
            logger.warning(
                "Rejected out-of-scope spatial access mutation '%s->%s' (%s)",
                sanitize_log_value(a),
                sanitize_log_value(b),
                sanitize_log_value(spec.kind),
            )
            continue
        norm_spec = spec.model_copy(update={"from_location_id": a, "to_location_id": b})
        if norm_spec.kind in ("world_unblocked", "world_relocked"):
            resolved.append(
                _apply_world_lock_mutation(
                    ctx,
                    norm_spec,
                    allowed_pairs=allowed_pairs,
                    reciprocal_pairs=reciprocal_pairs,
                )
            )
        elif norm_spec.kind in ("actor_access_granted", "actor_access_revoked"):
            mut = _apply_actor_access_mutation(
                ctx,
                norm_spec,
                allowed_actor_ids=allowed_actor_ids,
            )
            if mut is not None:
                resolved.append(mut)
        elif norm_spec.kind == "bind_item_key":
            mut = _apply_bind_item_key_mutation(
                ctx,
                norm_spec,
                eligible_npc_ids=eligible_npc_ids,
            )
            if mut is not None:
                resolved.append(mut)

    ctx.spatial_access_changes = resolved
