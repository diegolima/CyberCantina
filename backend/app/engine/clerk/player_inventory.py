"""Stage 4A.5 player / active-POV custody hydration and post-turn state settlement."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas.character import CharacterRecord, normalize_item_key
from app.schemas.persona import PersonaItemInstance, PersonaTurnStateSnapshot
from app.schemas.physical import (
    PhysicalStance,
    is_physical_state_established,
    normalize_physical_stance,
    resolve_post_turn_physical_state,
    sanitize_physical_context,
)
from app.schemas.spatial_links import _dedupe_schema_link_overrides
from app.schemas.turn import PlayerInventoryDelta

if TYPE_CHECKING:
    from app.engine.clerk.context import ClerkTurnContext


def _hydrate_pov_player_state(
    ctx: ClerkTurnContext,
    resolved_player_stance: PhysicalStance,
    resolved_player_context: str,
) -> None:
    """Hydrate `ctx.current_player_state` from prior turn, POV character snapshot, or persona seed."""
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
    pov_prev_st = (
        ctx.prev_states_by_char.get(eff_pov)
        or (ctx.prior_branch_turns[-1].character_states.get(eff_pov) if ctx.prior_branch_turns else None)
        or (ctx.completed_turn.character_states or {}).get(eff_pov)
    ) if eff_pov else None
    pov_char: CharacterRecord | None = (
        next((c for c in ctx.known_participants if c.id == eff_pov), None) if eff_pov else None
    )
    if pov_char is None and eff_pov and ctx.character is not None and ctx.character.id == eff_pov:
        pov_char = ctx.character
    if pov_char is None and eff_pov and callable(get_char_fn := getattr(ctx.repo, "get_character", None)):
        try:
            loaded = get_char_fn(eff_pov, campaign_id=ctx.campaign_id, valid_turn_ids=ctx.valid_turn_ids)
            if isinstance(loaded, CharacterRecord):
                pov_char = loaded
        except Exception:
            pov_char = None
    if pov_prev_st is not None or ((not ctx.is_persona_pov() or ctx.persona_snapshot is None) and pov_char is not None):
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


def _apply_player_inventory_ops(
    ctx: ClerkTurnContext,
) -> tuple[list[PersonaItemInstance], set[str], set[str], set[str], list[PersonaItemInstance]]:
    """Apply reconciled player-side transfers, prop claims, drops, consumes, equip/unequip, and acquisitions."""
    assert ctx.current_player_state is not None
    added_player_items: list[PersonaItemInstance] = []
    removed_player_item_ids: set[str] = set()
    equipped_ids: set[str] = set()
    unequipped_ids: set[str] = set()
    acquired_equipped: list[PersonaItemInstance] = []

    if not ctx.is_narrator_turn and not ctx.is_static_describe:
        out_ids = set(ctx.transferred_out_ids_by_holder.get("player", set()))
        out_ids |= set(getattr(ctx, "player_consumed_item_ids", set()) or set())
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
        prop_inst = PersonaItemInstance(
            id=claimed_prop.id,
            name=claimed_prop.name,
            note=claimed_prop.note,
            directives=getattr(claimed_prop, "directives", "") or "",
            flags=list(claimed_prop.flags),
            lore_id=claimed_prop.lore_id,
            is_secret=False,
            trigger_keywords=[claimed_prop.name.lower()],
            unlocks_links=[ov.model_copy() for ov in claimed_prop.unlocks_links],
        )
        if claimed_prop.id in (getattr(ctx, "player_claimed_prop_equipped_ids", set()) or set()):
            acquired_equipped.append(prop_inst)
        else:
            added_player_items.append(prop_inst)

    for acq_item in getattr(ctx, "player_acquired_inventory_items", ()) or ():
        if isinstance(acq_item, PersonaItemInstance):
            added_player_items.append(acq_item)
    for acq_eq in getattr(ctx, "player_acquired_equipped_items", ()) or ():
        if isinstance(acq_eq, PersonaItemInstance):
            acquired_equipped.append(acq_eq)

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

    if acquired_equipped:
        next_player_eq = list(ctx.current_player_state.equipped)
        for eq_inst in acquired_equipped:
            eq_key = normalize_item_key(eq_inst.name)
            if all(
                it.id != eq_inst.id and normalize_item_key(it.name) != eq_key
                for it in [*next_player_eq, *ctx.current_player_state.inventory]
            ):
                next_player_eq.append(eq_inst)
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"equipped": next_player_eq}
        )

    if not ctx.is_narrator_turn and not ctx.is_static_describe:
        req_equip_ids = set(getattr(ctx, "player_equip_item_ids", set()) or set())
        req_unequip_ids = set(getattr(ctx, "player_unequip_item_ids", set()) or set())
        if req_equip_ids or req_unequip_ids:
            cur_eq = list(ctx.current_player_state.equipped)
            cur_inv = list(ctx.current_player_state.inventory)
            final_eq: list[PersonaItemInstance] = []
            final_inv: list[PersonaItemInstance] = []
            for it in cur_eq:
                if it.id in req_unequip_ids and it.id not in req_equip_ids:
                    final_inv.append(it)
                    unequipped_ids.add(it.id)
                else:
                    final_eq.append(it)
            for it in cur_inv:
                if it.id in req_equip_ids:
                    final_eq.append(it)
                    equipped_ids.add(it.id)
                else:
                    final_inv.append(it)
            ctx.current_player_state = ctx.current_player_state.model_copy(
                update={"equipped": final_eq, "inventory": final_inv}
            )

    return added_player_items, removed_player_item_ids, equipped_ids, unequipped_ids, acquired_equipped


def settle_player_post_turn_state(
    ctx: ClerkTurnContext,
) -> tuple[PhysicalStance, str, list[PersonaItemInstance], set[str] | None]:
    """Settle player physical stance, custody transfers, item ops, and claimed prop `unlocks_links`."""
    if ctx.player_state_settled:
        return (
            normalize_physical_stance(ctx.resolved_player_stance),
            ctx.resolved_player_context,
            ctx.claimed_player_items,
            ctx.removed_player_item_ids,
        )

    if ctx.is_static_describe:
        resolved_player_stance = normalize_physical_stance(ctx.prev_player_stance)
        resolved_player_context = ctx.prev_player_context
        player_reset_reason = None
    else:
        raw_player_stance = normalize_physical_stance(ctx.world_delta.player_physical_stance)
        raw_player_ctx = sanitize_physical_context(ctx.world_delta.player_physical_context)
        prev_stance_norm = normalize_physical_stance(ctx.prev_player_stance)
        if (
            raw_player_stance == "unspecified"
            and not raw_player_ctx
            and is_physical_state_established(prev_stance_norm, ctx.prev_player_context)
        ):
            raw_player_stance = prev_stance_norm
            raw_player_ctx = ctx.prev_player_context
        resolved_player_stance, resolved_player_context, player_reset_reason = (
            resolve_post_turn_physical_state(
                prev_stance_norm,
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
    (
        added_player_items,
        removed_player_item_ids,
        equipped_ids,
        unequipped_ids,
        acquired_equipped,
    ) = _apply_player_inventory_ops(ctx)

    ctx.player_inventory_delta = PlayerInventoryDelta(
        added_items=list(added_player_items),
        removed_item_ids=set(removed_player_item_ids),
        equipped_item_ids=set(equipped_ids),
        unequipped_item_ids=set(unequipped_ids),
        acquired_equipped_items=list(acquired_equipped),
    )
    ctx.player_state_settled = True
    ctx.resolved_player_stance = resolved_player_stance
    ctx.resolved_player_context = resolved_player_context
    ctx.claimed_player_items = [*added_player_items, *acquired_equipped]
    ctx.removed_player_item_ids = removed_player_item_ids or None
    return (
        resolved_player_stance,
        resolved_player_context,
        ctx.claimed_player_items,
        ctx.removed_player_item_ids,
    )
