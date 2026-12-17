"""Phase 5 post-turn tracked item transfers, validation, and room-prop drop spawning."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.engine.character_agent import (
    item_names_match_word_bounded,
    normalize_inventory_item,
)
from app.engine.parties import is_character_mentioned_word_bounded
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
    coerce_item_list,
    normalize_item_key,
)
from app.schemas.persona import PersonaItemInstance, PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.turn import (
    CharacterAgentDelta,
    DroppedItemPropRecord,
    ItemTransferSpec,
    PreTurnAnalysis,
    ResolvedItemTransfer,
    SYNTHETIC_WAYPOINT_ACTORS,
    SpawnedLocationProp,
    TurnNodeRecord,
)

if TYPE_CHECKING:
    from app.engine.clerk.context import ClerkTurnContext


_GRAB_THEFT_ROLL_RE = re.compile(
    r"\b(?:grab|snatch|steal|pickpocket|pilfer|swipe|yank|wrest|disarm|pluck|take\s+by\s+force|sleight)\b",
    re.IGNORECASE,
)

_HEURISTIC_HANDOFF_RE = re.compile(
    r"\b(?:hands?\s+over|hands?\s+(?:you|her|him|them)|gives?\s+(?:you|her|him|them)|"
    r"passes?\s+(?:you|her|him|them)|"
    r"holds?\s+(?:it|the(?:\s+[^\s.!?]+){1,6})\s+out\s+(?:to|toward)\s+you|"
    r"extends?(?:\s+[^\s.!?]+){1,6}\s+(?:to|toward)\s+you|"
    r"offers?(?:\s+[^\s.!?]+){1,6}\s+to\s+you|"
    r"slips?(?:\s+[^\s.!?]+){1,6}\s+into\s+your\s+hand|"
    r"presses?(?:\s+[^\s.!?]+){1,6}\s+into\s+your\s+palm)\b",
    re.IGNORECASE,
)

_HEURISTIC_DROP_RE = re.compile(
    r"\b(?:drops?|sets?\s+down|places?\s+down|leaves?\s+behind|tosses?\s+(?:aside|down)|discards?)\b",
    re.IGNORECASE,
)

_FAILED_OUTCOME_TIERS: frozenset[str] = frozenset(
    {"Critical Failure", "Failure with Consequences", "Simple Failure"}
)


@dataclass
class PendingLocationDrop:
    """Validated 'location' drop awaiting Stage 3 end-location resolution."""

    transfer_index: int
    from_holder_id: str
    from_holder_name: str
    item: ItemInstance | PersonaItemInstance


def deterministic_dropped_prop_id(turn_id: str, item_id: str) -> str:
    """Return a deterministic prop ID distinct from item_id and prior claimed_prop_ids."""
    digest = hashlib.sha256(f"{turn_id}:{item_id}".encode()).hexdigest()[:10]
    return f"prop_{digest}"


def _collect_non_permanent_player_items(
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
) -> list[PersonaItemInstance]:
    source = current_player_state if current_player_state is not None else persona_snapshot
    if source is None:
        return []
    return [
        it
        for it in [*source.equipped, *source.inventory]
        if "permanent" not in it.flags and it.name.strip()
    ]


def build_transferable_items_prompt_block(
    *,
    persona_name: str | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
    scene_characters: Sequence[CharacterRecord],
    prev_states_by_char: dict[str, CharacterStateSnapshot],
    dormant_bundled_character_ids: set[str] | None,
    is_narrator_turn: bool,
    is_describe_turn: bool,
) -> str:
    """Render a compact non-permanent item roster for the World Clerk prompt."""
    if is_narrator_turn or is_describe_turn:
        return ""
    dormant_ids = dormant_bundled_character_ids or set()
    active_chars = [ch for ch in scene_characters if ch.id not in dormant_ids]
    lines: list[str] = []

    player_items = _collect_non_permanent_player_items(current_player_state, persona_snapshot)
    if player_items:
        p_label = (persona_name or "").strip() or "Player"
        items_str = ", ".join(f"id='{it.id}' \"{it.name}\"" for it in player_items)
        lines.append(f"- 'player' ({p_label}): {items_str}")

    for ch in active_chars:
        st = prev_states_by_char.get(ch.id)
        if st is None:
            continue
        npc_items = [
            it
            for it in coerce_item_list([*st.equipped, *st.inventory])
            if "permanent" not in it.flags and it.name.strip()
        ]
        if npc_items:
            items_str = ", ".join(f"id='{it.id}' \"{it.name}\"" for it in npc_items)
            lines.append(f"- '{ch.id}' ({ch.name}): {items_str}")

    if not lines:
        return ""
    valid_holders = ["'player'", *(f"'{ch.id}' ({ch.name})" for ch in active_chars)]
    return (
        "\nTransferable Held Items (non-permanent; match exact item_id):\n"
        + "\n".join(lines)
        + f"\nValid Transfer Holder IDs: {', '.join(valid_holders)}, and 'location' (destination only, for drops).\n"
    )


def build_previous_turn_disambiguation_block(
    prior_branch_turns: Sequence[TurnNodeRecord],
) -> str:
    """Return a short read-only previous-turn snippet skipping synthetic __arrival__ rows."""
    for turn in reversed(prior_branch_turns):
        if turn.actor_id in SYNTHETIC_WAYPOINT_ACTORS:
            continue
        u_msg = (turn.user_message or "").strip()
        prose = (turn.raw_prose or "").strip()
        if not u_msg and not prose:
            continue
        lines = [
            "\n<previous_turn_context>",
            "(Read-only previous turn snippet for pronoun/item disambiguation ONLY — never re-emit prior moves, flags, or transfers.)",
        ]
        if u_msg:
            lines.append(f"User: {u_msg[:350]}")
        if prose:
            lines.append(f"Response: {prose[:550]}")
        lines.append("</previous_turn_context>\n")
        return "\n".join(lines)
    return ""


def _build_holder_inventories(
    ctx: ClerkTurnContext,
) -> tuple[
    dict[str, str],
    dict[str, dict[str, ItemInstance | PersonaItemInstance]],
]:
    holder_names: dict[str, str] = {"player": ctx.eff_persona_name or "Player"}
    held_by_holder: dict[str, dict[str, ItemInstance | PersonaItemInstance]] = {"player": {}}

    player_source = (
        ctx.current_player_state
        if ctx.current_player_state is not None
        else (ctx.persona_snapshot if ctx.is_persona_pov() else None)
    )
    if player_source is not None:
        for pit in [*player_source.equipped, *player_source.inventory]:
            if pit.id and pit.name.strip():
                held_by_holder["player"][pit.id] = pit

    for ch in ctx.scene_characters:
        if ch.id in ctx.dormant_bundled_character_ids:
            continue
        holder_names[ch.id] = ch.name
        st = ctx.prev_states_by_char.get(ch.id)
        if st is None:
            held_by_holder[ch.id] = {}
            continue
        held_by_holder[ch.id] = {
            it.id: it
            for it in coerce_item_list([*st.equipped, *st.inventory])
            if it.id and it.name.strip()
        }
    return holder_names, held_by_holder


def _is_blocked_by_failed_grab_roll(
    pre_turn: PreTurnAnalysis,
    *,
    from_id: str,
    to_id: str,
    item_name: str,
    char_deltas: dict[str, CharacterAgentDelta],
) -> bool:
    if to_id != "player" or from_id == "player":
        return False
    donor_delta = char_deltas.get(from_id)
    if donor_delta is not None and any(
        item_names_match_word_bounded(r, item_name) for r in donor_delta.items_removed
    ):
        return False
    item_low = item_name.strip().lower()
    for roll in pre_turn.room_mechanics_rolls():
        desc = f"{roll.action_description} {roll.skill_or_approach}"
        desc_low = desc.lower()
        is_grab_context = bool(
            _GRAB_THEFT_ROLL_RE.search(desc) or (item_low and item_low in desc_low)
        )
        if roll.character_id is None and roll.outcome_tier in _FAILED_OUTCOME_TIERS:
            if is_grab_context:
                return True
        if (
            roll.character_id == from_id
            and roll.check_role == "contested_reaction"
            and roll.outcome_tier in ("Clean Success", "Critical Success")
            and (is_grab_context or "resist" in desc_low)
        ):
            return True
    return False


def _strip_transfer_from_char_deltas(
    char_deltas: dict[str, CharacterAgentDelta],
    *,
    from_id: str,
    to_id: str,
    item_name: str,
) -> None:
    def _matches(raw_entry: str) -> bool:
        clean = raw_entry.strip().lstrip("+-").strip()
        return bool(clean) and (
            item_names_match_word_bounded(clean, item_name)
            or normalize_inventory_item(clean) == normalize_inventory_item(item_name)
        )

    if from_id in char_deltas:
        fd = char_deltas[from_id]
        new_rem = [r for r in fd.items_removed if not _matches(r)]
        new_cons = [c for c in fd.items_consumed if not _matches(c)]
        new_eq = [
            e
            for e in fd.items_equipped
            if not (e.strip().startswith("-") and _matches(e))
        ]
        new_ob = [
            o
            for o in fd.items_obtained
            if not (o.strip().startswith("-") and _matches(o))
        ]
        if (
            len(new_rem) != len(fd.items_removed)
            or len(new_cons) != len(fd.items_consumed)
            or len(new_eq) != len(fd.items_equipped)
            or len(new_ob) != len(fd.items_obtained)
        ):
            char_deltas[from_id] = fd.model_copy(
                update={
                    "items_removed": new_rem,
                    "items_consumed": new_cons,
                    "items_equipped": new_eq,
                    "items_obtained": new_ob,
                }
            )

    if to_id in char_deltas:
        td = char_deltas[to_id]
        new_ob = [
            o
            for o in td.items_obtained
            if o.strip().startswith("-") or not _matches(o)
        ]
        new_eq = [
            e
            for e in td.items_equipped
            if e.strip().startswith("-") or not _matches(e)
        ]
        if len(new_ob) != len(td.items_obtained) or len(new_eq) != len(td.items_equipped):
            char_deltas[to_id] = td.model_copy(
                update={"items_obtained": new_ob, "items_equipped": new_eq}
            )


def _to_persona_item(
    item: ItemInstance | PersonaItemInstance,
    *,
    is_whisper_only: bool,
) -> PersonaItemInstance:
    if isinstance(item, PersonaItemInstance):
        kws = list(item.trigger_keywords) or [item.name.lower()]
        return item.model_copy(
            update={"is_secret": is_whisper_only, "trigger_keywords": kws}
        )
    return PersonaItemInstance(
        id=item.id,
        name=item.name,
        note=item.note,
        directives=getattr(item, "directives", "") or "",
        flags=list(item.flags),
        lore_id=item.lore_id,
        is_secret=is_whisper_only,
        trigger_keywords=[item.name.lower()],
        unlocks_links=[ov.model_copy() for ov in item.unlocks_links],
    )


def _to_npc_item(item: ItemInstance | PersonaItemInstance) -> ItemInstance:
    return ItemInstance(
        id=item.id,
        name=item.name,
        note=item.note,
        directives=getattr(item, "directives", "") or "",
        flags=list(item.flags),
        lore_id=item.lore_id,
        unlocks_links=[ov.model_copy() for ov in item.unlocks_links],
    )


def reconcile_validated_item_transfers(ctx: ClerkTurnContext) -> None:
    """Validate Clerk item_transfers deterministically and strip conflicts from char_deltas."""
    ctx.validated_item_transfers = []
    ctx.transferred_out_ids_by_holder = {}
    ctx.transferred_in_items_by_holder = {}
    ctx.pending_location_drops = []
    ctx.whisper_secret_player_unlocks = []
    ctx.dropped_item_props = []

    if ctx.is_narrator_turn or ctx.is_static_describe or not ctx.world_delta.item_transfers:
        return

    holder_names, held_by_holder = _build_holder_inventories(ctx)
    valid_recipients = set(holder_names.keys()) | {"location"}
    is_whisper_only = bool(
        ctx.decomposed_msg is not None
        and not ctx.decomposed_msg.public_text.strip()
        and ctx.decomposed_msg.whispers_by_character_id
    )
    seen_donor_items: set[tuple[str, str]] = set()

    for spec in ctx.world_delta.item_transfers:
        from_id = (spec.from_holder_id or "").strip()
        to_id = (spec.to_holder_id or "").strip()
        item_id = (spec.item_id or "").strip()
        if (
            not item_id
            or from_id not in held_by_holder
            or to_id not in valid_recipients
            or from_id == to_id
            or (from_id, item_id) in seen_donor_items
        ):
            continue
        item = held_by_holder[from_id].get(item_id)
        if item is None:
            continue
        from_name = holder_names[from_id]
        if "permanent" in item.flags:
            ctx.arbitration_notes.append(
                f"[{item.name}] Permanent flag protected custody on {from_name} (transfer vetoed)."
            )
            continue
        if _is_blocked_by_failed_grab_roll(
            ctx.completed_turn.pre_turn,
            from_id=from_id,
            to_id=to_id,
            item_name=item.name,
            char_deltas=ctx.char_deltas,
        ):
            ctx.arbitration_notes.append(
                f"[{item.name}] Failed roll blocked unwilling transfer from {from_name}."
            )
            continue

        seen_donor_items.add((from_id, item_id))
        ctx.transferred_out_ids_by_holder.setdefault(from_id, set()).add(item_id)
        _strip_transfer_from_char_deltas(
            ctx.char_deltas, from_id=from_id, to_id=to_id, item_name=item.name
        )

        if to_id == "location":
            t_idx = len(ctx.validated_item_transfers)
            ctx.validated_item_transfers.append(
                ResolvedItemTransfer(
                    item_id=item.id,
                    item_name=item.name,
                    from_holder_id=from_id,
                    from_holder_name=from_name,
                    to_holder_id="location",
                    to_holder_name=ctx.active_location.name,
                    spawned_prop_id=None,
                )
            )
            ctx.pending_location_drops.append(
                PendingLocationDrop(
                    transfer_index=t_idx,
                    from_holder_id=from_id,
                    from_holder_name=from_name,
                    item=item,
                )
            )
            continue

        if to_id == "player":
            p_item = _to_persona_item(item, is_whisper_only=is_whisper_only)
            ctx.transferred_in_items_by_holder.setdefault("player", []).append(p_item)
            if is_whisper_only and from_id != "player":
                ctx.whisper_secret_player_unlocks.append((from_id, item.id, item.name))
        else:
            n_item = _to_npc_item(item)
            ctx.transferred_in_items_by_holder.setdefault(to_id, []).append(n_item)

        ctx.validated_item_transfers.append(
            ResolvedItemTransfer(
                item_id=item.id,
                item_name=item.name,
                from_holder_id=from_id,
                from_holder_name=from_name,
                to_holder_id=to_id,
                to_holder_name=holder_names[to_id],
                spawned_prop_id=None,
            )
        )


def apply_npc_validated_transfers(
    ctx: ClerkTurnContext,
    char_id: str,
    equipped: list[ItemInstance],
    inventory: list[ItemInstance],
) -> tuple[list[ItemInstance], list[ItemInstance]]:
    """Apply validated Clerk transfers (removals across equipped/inventory + carried additions)."""
    out_ids = ctx.transferred_out_ids_by_holder.get(char_id, set())
    in_items = [
        it
        for it in ctx.transferred_in_items_by_holder.get(char_id, [])
        if isinstance(it, ItemInstance)
    ]

    next_eq = [
        it
        for it in equipped
        if "permanent" in it.flags or it.id not in out_ids
    ]
    next_inv = [
        it
        for it in inventory
        if "permanent" in it.flags or it.id not in out_ids
    ]
    present_ids = {it.id for it in [*next_eq, *next_inv]}
    present_keys = {normalize_item_key(it.name) for it in [*next_eq, *next_inv]}
    for added in in_items:
        k = normalize_item_key(added.name)
        if added.id not in present_ids and k not in present_keys:
            next_inv.append(added)
            present_ids.add(added.id)
            present_keys.add(k)
    return next_eq, next_inv


def _resolve_location_name(ctx: ClerkTurnContext, loc_id: str) -> str:
    if loc_id == ctx.active_location.id:
        return ctx.active_location.name
    for nb in ctx.neighbors:
        if nb.destination.id == loc_id:
            return nb.destination.name
    world_obj = ctx.world_rec or ctx.world_for_secrets
    if world_obj is not None:
        for loc in getattr(world_obj, "locations", ()) or ():
            if loc.id == loc_id:
                return loc.name
    try:
        return ctx.repo.get_location(loc_id).name
    except Exception:
        return loc_id


def _make_spawned_prop_and_record(
    *,
    turn_id: str,
    item: ItemInstance | PersonaItemInstance,
    from_holder_id: str,
    from_holder_name: str,
    loc_id: str,
    loc_name: str,
) -> tuple[SpawnedLocationProp, DroppedItemPropRecord]:
    prop_id = deterministic_dropped_prop_id(turn_id, item.id)
    prop = SpawnedLocationProp(
        id=prop_id,
        location_id=loc_id,
        name=item.name,
        note=item.note,
        directives=getattr(item, "directives", "") or "",
        flags=list(item.flags),
        lore_id=item.lore_id,
        unlocks_links=[ov.model_copy() for ov in item.unlocks_links],
        is_hidden=False,
        auto_spawned=False,
    )
    record = DroppedItemPropRecord(
        prop_id=prop_id,
        item_id=item.id,
        item_name=item.name,
        from_character_id=from_holder_id,
        from_character_name=from_holder_name,
        location_id=loc_id,
        location_name=loc_name,
    )
    return prop, record


def materialize_location_drops_and_unclaimed_props(
    ctx: ClerkTurnContext,
    unclaimed_donor_pool: Sequence[tuple[str, ItemInstance]],
) -> None:
    """Spawn visible room props for 'location' drops and unclaimed non-permanent NPC removals."""
    if ctx.is_narrator_turn or ctx.is_static_describe:
        return

    new_props: list[SpawnedLocationProp] = []
    seen_prop_ids: set[str] = set()
    chars_by_id = {c.id: c for c in ctx.scene_characters}

    for drop in ctx.pending_location_drops:
        drop_loc_id = (
            ctx.new_location_id
            if drop.from_holder_id == "player"
            else ctx.resolved_end_locs.get(drop.from_holder_id, ctx.active_location.id)
        )
        loc_name = _resolve_location_name(ctx, drop_loc_id)
        prop, record = _make_spawned_prop_and_record(
            turn_id=ctx.completed_turn.id,
            item=drop.item,
            from_holder_id=drop.from_holder_id,
            from_holder_name=drop.from_holder_name,
            loc_id=drop_loc_id,
            loc_name=loc_name,
        )
        if prop.id not in seen_prop_ids:
            seen_prop_ids.add(prop.id)
            new_props.append(prop)
            ctx.dropped_item_props.append(record)
        if 0 <= drop.transfer_index < len(ctx.validated_item_transfers):
            ctx.validated_item_transfers[drop.transfer_index] = ctx.validated_item_transfers[
                drop.transfer_index
            ].model_copy(update={"to_holder_name": loc_name, "spawned_prop_id": prop.id})

    for donor_id, inst in unclaimed_donor_pool:
        if "permanent" in inst.flags:
            continue
        if inst.id in ctx.transferred_out_ids_by_holder.get(donor_id, set()):
            continue
        drop_loc_id = ctx.resolved_end_locs.get(donor_id, ctx.active_location.id)
        loc_name = _resolve_location_name(ctx, drop_loc_id)
        donor_name = chars_by_id[donor_id].name if donor_id in chars_by_id else donor_id
        prop, record = _make_spawned_prop_and_record(
            turn_id=ctx.completed_turn.id,
            item=inst,
            from_holder_id=donor_id,
            from_holder_name=donor_name,
            loc_id=drop_loc_id,
            loc_name=loc_name,
        )
        if prop.id in seen_prop_ids:
            continue
        seen_prop_ids.add(prop.id)
        new_props.append(prop)
        ctx.dropped_item_props.append(record)

    if new_props and ctx.updated_world_snapshot is not None:
        merged_by_id: dict[str, SpawnedLocationProp] = {
            sp.id: sp for sp in (ctx.updated_world_snapshot.spawned_props or [])
        }
        for sp in new_props:
            merged_by_id[sp.id] = sp
        ctx.updated_world_snapshot = ctx.updated_world_snapshot.model_copy(
            update={"spawned_props": list(merged_by_id.values())}
        )


def _is_heuristic_grab_blocked(
    pre_turn: PreTurnAnalysis,
    *,
    donor_id: str | None = None,
) -> bool:
    for r in pre_turn.room_mechanics_rolls():
        desc = f"{r.action_description} {r.skill_or_approach}"
        desc_low = desc.lower()
        grab_word = bool(_GRAB_THEFT_ROLL_RE.search(desc))
        if r.character_id is None and r.outcome_tier in _FAILED_OUTCOME_TIERS and grab_word:
            return True
        if (
            donor_id is not None
            and r.character_id == donor_id
            and r.check_role == "contested_reaction"
            and r.outcome_tier in ("Clean Success", "Critical Success")
            and (grab_word or "resist" in desc_low)
        ):
            return True
    return False


def _matches_exact_item_phrase(text: str, item_name: str) -> bool:
    clean = item_name.strip()
    if len(clean) < 2:
        return False
    return bool(re.search(rf"\b{re.escape(clean)}\b", text, re.IGNORECASE))


def extract_heuristic_item_transfers(
    *,
    user_message: str,
    raw_prose: str,
    pre_turn: PreTurnAnalysis,
    present_characters: Sequence[CharacterRecord] | None,
    prev_states_by_char: dict[str, CharacterStateSnapshot] | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
    dormant_bundled_character_ids: set[str] | None = None,
) -> list[ItemTransferSpec]:
    """Conservative LLM-error fallback for explicit tracked-item handoffs and drops."""
    if not raw_prose.strip() and not user_message.strip():
        return []
    dormant = dormant_bundled_character_ids or set()
    active_chars = [ch for ch in (present_characters or ()) if ch.id not in dormant]
    transfers: list[ItemTransferSpec] = []
    seen_donor_items: set[tuple[str, str]] = set()

    if prev_states_by_char and _HEURISTIC_HANDOFF_RE.search(raw_prose):
        for ch in active_chars:
            if _is_heuristic_grab_blocked(pre_turn, donor_id=ch.id):
                continue
            st = prev_states_by_char.get(ch.id)
            if st is None:
                continue
            for it in coerce_item_list([*st.equipped, *st.inventory]):
                if "permanent" in it.flags or (ch.id, it.id) in seen_donor_items:
                    continue
                if _matches_exact_item_phrase(raw_prose, it.name):
                    transfers.append(
                        ItemTransferSpec(
                            item_id=it.id,
                            from_holder_id=ch.id,
                            to_holder_id="player",
                        )
                    )
                    seen_donor_items.add((ch.id, it.id))
                    break

    player_items = _collect_non_permanent_player_items(current_player_state, persona_snapshot)
    if player_items and user_message.strip():
        u_low = user_message.lower()
        if _HEURISTIC_DROP_RE.search(u_low):
            for pit in player_items:
                if (
                    ("player", pit.id) not in seen_donor_items
                    and _matches_exact_item_phrase(user_message, pit.name)
                ):
                    transfers.append(
                        ItemTransferSpec(
                            item_id=pit.id,
                            from_holder_id="player",
                            to_holder_id="location",
                        )
                    )
                    seen_donor_items.add(("player", pit.id))
        elif active_chars and re.search(r"\b(?:hand|give|pass|return)\b", u_low):
            target_char = next(
                (
                    ch
                    for ch in active_chars
                    if is_character_mentioned_word_bounded(ch.name, user_message)
                ),
                active_chars[0] if len(active_chars) == 1 else None,
            )
            if target_char is not None:
                for pit in player_items:
                    if (
                        ("player", pit.id) not in seen_donor_items
                        and _matches_exact_item_phrase(user_message, pit.name)
                    ):
                        transfers.append(
                            ItemTransferSpec(
                                item_id=pit.id,
                                from_holder_id="player",
                                to_holder_id=target_char.id,
                            )
                        )
                        seen_donor_items.add(("player", pit.id))

    return transfers
