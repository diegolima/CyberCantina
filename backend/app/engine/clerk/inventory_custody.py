"""Custody table collection and holder/item normalization for Step-2 Inventory Clerk."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from app.engine.clerk.context import ClerkTurnContext
from app.schemas.character import CharacterRecord, ItemInstance, normalize_item_key
from app.schemas.persona import PersonaItemInstance
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

_PLAYER_LITERAL_ALIASES = frozenset({"player", "user"})


@dataclass
class CustodyState:
    """Mutable custody table built from start-of-turn player, NPC, and prop state."""

    holder_items: dict[str, dict[str, tuple[ItemInstance | PersonaItemInstance, Literal["equipped", "inventory"]]]]
    holder_names: dict[str, str]
    valid_holders: set[str]
    char_by_id: dict[str, CharacterRecord]
    eff_pov: str | None


def _to_persona_item_full(
    item: ItemInstance | PersonaItemInstance, *, is_secret: bool | None = None
) -> PersonaItemInstance:
    return PersonaItemInstance(
        id=item.id,
        name=item.name,
        note=item.note,
        directives=getattr(item, "directives", "") or "",
        flags=list(item.flags),
        lore_id=item.lore_id,
        is_secret=item.is_secret if is_secret is None else is_secret,
        trigger_keywords=list(item.trigger_keywords),
        unlocks_links=[ov.model_copy() for ov in item.unlocks_links],
    )


def _to_npc_item_full(item: ItemInstance | PersonaItemInstance) -> ItemInstance:
    return ItemInstance(
        id=item.id,
        name=item.name,
        note=item.note,
        directives=getattr(item, "directives", "") or "",
        flags=list(item.flags),
        lore_id=item.lore_id,
        is_secret=item.is_secret,
        trigger_keywords=list(item.trigger_keywords),
        unlocks_links=[ov.model_copy() for ov in item.unlocks_links],
    )


def _copy_with_secret(
    item: ItemInstance | PersonaItemInstance, is_secret: bool
) -> ItemInstance | PersonaItemInstance:
    if isinstance(item, PersonaItemInstance):
        return _to_persona_item_full(item, is_secret=is_secret)
    return item.model_copy(update={"is_secret": is_secret})


def collect_custody_state(ctx: ClerkTurnContext) -> CustodyState:
    """Build start-of-turn held item table for 'player' and co-present NPCs."""
    eff_pov = ctx.effective_pov_actor_id()
    holder_items: dict[str, dict[str, tuple[ItemInstance | PersonaItemInstance, Literal["equipped", "inventory"]]]] = {}
    holder_names: dict[str, str] = {}
    char_by_id: dict[str, CharacterRecord] = {}
    valid_holders: set[str] = set()

    if not ctx.is_narrator_turn:
        valid_holders.add("player")
        holder_names["player"] = ctx.eff_persona_name or "Player"
        p_map: dict[str, tuple[ItemInstance | PersonaItemInstance, Literal["equipped", "inventory"]]] = {}
        eq_src: list[ItemInstance | PersonaItemInstance] = []
        inv_src: list[ItemInstance | PersonaItemInstance] = []
        if ctx.current_player_state is not None:
            eq_src = list(ctx.current_player_state.equipped)
            inv_src = list(ctx.current_player_state.inventory)
        elif eff_pov:
            pov_st = (
                ctx.prev_states_by_char.get(eff_pov)
                or (ctx.prior_branch_turns[-1].character_states.get(eff_pov) if ctx.prior_branch_turns else None)
                or (ctx.completed_turn.character_states or {}).get(eff_pov)
            )
            if pov_st is not None:
                eq_src = [_to_persona_item_full(it) for it in pov_st.equipped]
                inv_src = [_to_persona_item_full(it) for it in pov_st.inventory]
            elif ctx.is_persona_pov() and ctx.persona_snapshot is not None:
                eq_src = list(ctx.persona_snapshot.equipped)
                inv_src = list(ctx.persona_snapshot.inventory)
            else:
                pov_char = next((c for c in ctx.known_participants if c.id == eff_pov), None)
                if pov_char is None and ctx.character is not None and ctx.character.id == eff_pov:
                    pov_char = ctx.character
                if pov_char is not None:
                    eq_src = [_to_persona_item_full(it) for it in pov_char.equipped]
                    inv_src = [_to_persona_item_full(it) for it in pov_char.inventory]
        elif ctx.persona_snapshot is not None:
            eq_src = list(ctx.persona_snapshot.equipped)
            inv_src = list(ctx.persona_snapshot.inventory)
        for it in eq_src:
            if it.name.strip():
                p_map[it.id] = (_to_persona_item_full(it), "equipped")
        for it in inv_src:
            if it.name.strip() and it.id not in p_map:
                p_map[it.id] = (_to_persona_item_full(it), "inventory")
        holder_items["player"] = p_map

    for c in ctx.scene_characters:
        if c.id in ctx.dormant_bundled_character_ids or (eff_pov and c.id == eff_pov):
            continue
        char_by_id[c.id] = c
        valid_holders.add(c.id)
        holder_names[c.id] = c.name
        st = ctx.prev_states_by_char.get(c.id)
        src_eq = st.equipped if st is not None else c.equipped
        src_inv = st.inventory if st is not None else c.inventory
        n_map: dict[str, tuple[ItemInstance | PersonaItemInstance, Literal["equipped", "inventory"]]] = {}
        for it in src_eq:
            if it.name.strip():
                n_map[it.id] = (_to_npc_item_full(it), "equipped")
        for it in src_inv:
            if it.name.strip() and it.id not in n_map:
                n_map[it.id] = (_to_npc_item_full(it), "inventory")
        holder_items[c.id] = n_map

    return CustodyState(
        holder_items=holder_items,
        holder_names=holder_names,
        valid_holders=valid_holders,
        char_by_id=char_by_id,
        eff_pov=eff_pov,
    )


def normalize_holder_id(raw: str | None, custody: CustodyState, ctx: ClerkTurnContext) -> str | None:
    """Normalize LLM-emitted holder strings ('user', POV ID, NPC name) into canonical holder IDs."""
    if not raw or not str(raw).strip():
        return None
    cleaned = str(raw).strip()
    low = cleaned.lower()
    if "player" in custody.valid_holders:
        if low in _PLAYER_LITERAL_ALIASES:
            return "player"
        if custody.eff_pov and cleaned == custody.eff_pov:
            return "player"
        if ctx.persona_snapshot is not None and cleaned == ctx.persona_snapshot.id:
            return "player"
        if ctx.eff_persona_name and low == ctx.eff_persona_name.strip().lower():
            return "player"

    if cleaned in custody.valid_holders:
        return cleaned

    exact_matches = [cid for cid, c in custody.char_by_id.items() if c.name.strip().lower() == low]
    if len(exact_matches) == 1:
        return exact_matches[0]
    alias_matches = [
        cid
        for cid, c in custody.char_by_id.items()
        if any(a.strip().lower() == low for a in (c.address_aliases or []))
    ]
    if len(alias_matches) == 1:
        return alias_matches[0]
    return None


def _resolve_held_item(
    custody: CustodyState,
    holder_id: str,
    raw_item_id: str | None,
    raw_name: str | None,
) -> tuple[ItemInstance | PersonaItemInstance, Literal["equipped", "inventory"]] | None:
    held = custody.holder_items.get(holder_id, {})
    if raw_item_id and raw_item_id in held:
        return held[raw_item_id]

    cand_label = raw_item_id or raw_name or ""
    cand_key = normalize_item_key(cand_label)
    if not cand_key:
        return None
    name_matches = [
        entry for entry in held.values() if normalize_item_key(entry[0].name) == cand_key
    ]
    if len(name_matches) == 1:
        logger.warning(
            "Inventory clerk resolved item_id fallback by unique name on holder=%s item=%s -> %s",
            sanitize_log_value(holder_id),
            sanitize_log_value(cand_label),
            sanitize_log_value(name_matches[0][0].id),
        )
        return name_matches[0]
    return None
