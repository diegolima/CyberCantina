"""Single-owner Step-2 Inventory Clerk virtual custody simulation and reconciliation."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Literal

from app.engine.character_agent import (
    clean_equipped_display_label,
    items_near_duplicate,
)
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.inventory_custody import (
    CustodyState,
    _copy_with_secret,
    _resolve_held_item,
    _to_npc_item_full,
    _to_persona_item_full,
    collect_custody_state,
    normalize_holder_id,
)
from app.engine.clerk.item_transfers import (
    PendingLocationDrop,
    _is_blocked_by_failed_grab_roll,
    _resolve_location_name,
)
from app.schemas.character import ItemInstance, normalize_item_key
from app.schemas.persona import PersonaItemInstance
from app.schemas.turn import (
    CharacterAgentDelta,
    InventoryOperationSpec,
    PropClaim,
    ResolvedItemTransfer,
)
from app.schemas.world import LocationProp
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

_CONTESTED_SUCCESS_TIERS = frozenset({"Clean Success", "Critical Success", "Partial Success"})


@dataclass
class InventoryPreviewIssues:
    """Validation and near-duplicate collision diagnostics for corrective retry."""

    invalid_reasons: list[str] = field(default_factory=list)
    collision_notes: list[str] = field(default_factory=list)

    @property
    def needs_retry(self) -> bool:
        return bool(self.invalid_reasons or self.collision_notes)


@dataclass
class _SimAccumulator:
    """Accumulates committed Stage 2/4 outputs across sequential inventory operations."""

    claimed_props_remaining: dict[str, LocationProp]
    ended_item_ids: set[str] = field(default_factory=set)
    start_held_by_holder: dict[str, set[str]] = field(default_factory=dict)
    validated_claimed_props: list[PropClaim] = field(default_factory=list)
    claimed_props_by_holder: dict[str, list[LocationProp]] = field(default_factory=dict)
    npc_claimed_prop_equipped_ids: dict[str, set[str]] = field(default_factory=dict)
    player_claimed_prop_equipped_ids: set[str] = field(default_factory=set)
    validated_item_transfers: list[ResolvedItemTransfer] = field(default_factory=list)
    pending_location_drops: list[PendingLocationDrop] = field(default_factory=list)
    transferred_out_ids: dict[str, set[str]] = field(default_factory=dict)
    transferred_in_items: dict[str, list[ItemInstance | PersonaItemInstance]] = field(default_factory=dict)
    consumed_ids: dict[str, set[str]] = field(default_factory=dict)
    acquired_inventory: dict[str, list[ItemInstance | PersonaItemInstance]] = field(default_factory=dict)
    acquired_equipped: dict[str, list[ItemInstance | PersonaItemInstance]] = field(default_factory=dict)
    equip_ids: dict[str, set[str]] = field(default_factory=dict)
    unequip_ids: dict[str, set[str]] = field(default_factory=dict)
    seized_from_me: dict[str, list[str]] = field(default_factory=dict)
    whisper_unlocks: list[tuple[str, str, str]] = field(default_factory=list)
    arbitration_notes: list[str] = field(default_factory=list)
    npc_delta_labels: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    player_delta_labels: dict[str, list[str]] = field(default_factory=dict)


def _record_label(bucket_map: dict[str, list[str]], key: str, label: str) -> None:
    clean = label.strip()
    if not clean:
        return
    arr = bucket_map.setdefault(key, [])
    if clean not in arr:
        arr.append(clean)


def _record_npc_label(acc: _SimAccumulator, char_id: str, field_name: str, label: str) -> None:
    per_char = acc.npc_delta_labels.setdefault(char_id, {})
    _record_label(per_char, field_name, label)


def _has_contested_grab_success(ctx: ClerkTurnContext, *, from_id: str, to_id: str, item_name: str) -> bool:
    if to_id != "player" or from_id == "player":
        return False
    pre_turn = ctx.completed_turn.pre_turn
    if pre_turn is None:
        return False
    item_low = item_name.strip().lower()
    for roll in pre_turn.room_mechanics_rolls():
        desc_low = f"{roll.action_description} {roll.skill_or_approach}".lower()
        if not any(tok in desc_low for tok in ("steal", "snatch", "grab", "wrest", "disarm", "pickpocket", "take")):
            if not (item_low and item_low in desc_low):
                continue
        if roll.character_id is None and roll.outcome_tier in _CONTESTED_SUCCESS_TIERS:
            return True
    return False


def _deterministic_new_item_id(turn_id: str, holder_id: str, item_name: str) -> str:
    norm = normalize_item_key(item_name) or "item"
    digest = hashlib.sha256(f"{turn_id}:{holder_id}:{norm}".encode()).hexdigest()[:10]
    return f"item_{digest}"


def _holder_has_item_name(
    custody: CustodyState, holder_id: str, item_id: str, item_name: str
) -> bool:
    target_key = normalize_item_key(item_name)
    for held_it, _ in custody.holder_items.get(holder_id, {}).values():
        if held_it.id == item_id:
            return True
        if target_key and normalize_item_key(held_it.name) == target_key:
            return True
    return False


def _remove_transient_item_records(acc: _SimAccumulator, holder_id: str, item_id: str) -> None:
    """Clear freshly claimed/acquired entries when a same-turn subsequent op moves or ends custody."""
    acc.claimed_props_by_holder[holder_id] = [
        p for p in acc.claimed_props_by_holder.get(holder_id, []) if p.id != item_id
    ]
    acc.acquired_inventory[holder_id] = [
        it for it in acc.acquired_inventory.get(holder_id, []) if it.id != item_id
    ]
    acc.acquired_equipped[holder_id] = [
        it for it in acc.acquired_equipped.get(holder_id, []) if it.id != item_id
    ]
    acc.player_claimed_prop_equipped_ids.discard(item_id)
    if holder_id in acc.npc_claimed_prop_equipped_ids:
        acc.npc_claimed_prop_equipped_ids[holder_id].discard(item_id)


def _step_transfer(
    ctx: ClerkTurnContext,
    custody: CustodyState,
    acc: _SimAccumulator,
    op: InventoryOperationSpec,
    *,
    commit: bool,
    issues: InventoryPreviewIssues,
) -> None:
    from_h = normalize_holder_id(op.from_holder_id, custody, ctx)
    to_h = normalize_holder_id(op.to_holder_id, custody, ctx)
    if from_h is None or to_h is None or from_h == to_h:
        issues.invalid_reasons.append(
            f"transfer rejected: invalid holders from={op.from_holder_id!r} to={op.to_holder_id!r}"
        )
        return
    resolved = _resolve_held_item(custody, from_h, op.item_id, op.name)
    if resolved is None:
        issues.invalid_reasons.append(f"transfer rejected: holder '{from_h}' does not hold '{op.item_id}'")
        return
    item, _ = resolved
    if "permanent" in item.flags:
        note = f"Permanent lock: kept '{item.name}' on {custody.holder_names.get(from_h, from_h)}."
        acc.arbitration_notes.append(note)
        return
    pre_turn = ctx.completed_turn.pre_turn
    if pre_turn is not None and _is_blocked_by_failed_grab_roll(
        pre_turn, from_id=from_h, to_id=to_h, item_name=item.name, char_deltas={}
    ):
        acc.arbitration_notes.append(f"Failed roll blocked transfer of '{item.name}' to {custody.holder_names.get(to_h, to_h)}.")
        return
    if _holder_has_item_name(custody, to_h, item.id, item.name):
        issues.invalid_reasons.append(f"transfer rejected: recipient '{to_h}' already holds '{item.name}'")
        return

    custody.holder_items[from_h].pop(item.id, None)
    whispers_map = getattr(ctx.decomposed_msg, "whispers_by_character_id", None) or {}
    whisper_targets = list(whispers_map.keys())
    is_whisper_only = bool(whisper_targets) and not (
        getattr(ctx.decomposed_msg, "public_text", "") or ""
    ).strip()
    make_secret = item.is_secret
    if to_h == "player":
        make_secret = is_whisper_only and not ctx.is_narrator_turn
        if make_secret and from_h != "player":
            acc.whisper_unlocks.append((from_h, item.id, item.name))

    transferred_item: ItemInstance | PersonaItemInstance = (
        _to_persona_item_full(item, is_secret=make_secret)
        if to_h == "player"
        else _copy_with_secret(_to_npc_item_full(item), make_secret)
    )
    custody.holder_items[to_h][item.id] = (transferred_item, "inventory")
    if not commit:
        return

    if op.unwilling or _has_contested_grab_success(ctx, from_id=from_h, to_id=to_h, item_name=item.name):
        seized = acc.seized_from_me.setdefault(from_h, [])
        if to_h not in seized:
            seized.append(to_h)

    if item.id in acc.start_held_by_holder.get(from_h, set()):
        acc.transferred_out_ids.setdefault(from_h, set()).add(item.id)
    else:
        _remove_transient_item_records(acc, from_h, item.id)

    acc.transferred_in_items.setdefault(to_h, []).append(transferred_item)
    acc.validated_item_transfers.append(
        ResolvedItemTransfer(
            item_id=item.id,
            item_name=item.name,
            from_holder_id=from_h,
            from_holder_name=custody.holder_names.get(from_h, from_h),
            to_holder_id=to_h,
            to_holder_name=custody.holder_names.get(to_h, to_h),
            unwilling=bool(op.unwilling),
        )
    )
    if from_h == "player":
        _record_label(acc.player_delta_labels, "removed", item.name)
    else:
        _record_npc_label(acc, from_h, "items_removed", item.name)
    if to_h == "player":
        _record_label(acc.player_delta_labels, "obtained", item.name)
    else:
        _record_npc_label(acc, to_h, "items_obtained", item.name)


def _step_claim_prop(
    ctx: ClerkTurnContext,
    custody: CustodyState,
    acc: _SimAccumulator,
    op: InventoryOperationSpec,
    *,
    commit: bool,
    issues: InventoryPreviewIssues,
) -> None:
    holder = normalize_holder_id(op.holder_id, custody, ctx)
    if holder is None or not op.prop_id or op.prop_id not in acc.claimed_props_remaining:
        issues.invalid_reasons.append(f"claim_prop rejected: holder={op.holder_id!r} prop={op.prop_id!r}")
        return
    prop = acc.claimed_props_remaining[op.prop_id]
    pre_turn = ctx.completed_turn.pre_turn
    if pre_turn is not None and _is_blocked_by_failed_grab_roll(
        pre_turn, from_id="location", to_id=holder, item_name=prop.name, char_deltas={}
    ):
        acc.arbitration_notes.append(f"Failed roll blocked pickup of room prop '{prop.name}'.")
        return
    if _holder_has_item_name(custody, holder, prop.id, prop.name):
        issues.invalid_reasons.append(f"claim_prop rejected: '{holder}' already holds '{prop.name}'")
        return

    acc.claimed_props_remaining.pop(prop.id)
    bucket: Literal["equipped", "inventory"] = "equipped" if op.bucket == "equipped" else "inventory"
    inst: ItemInstance | PersonaItemInstance = (
        _to_persona_item_full(prop.to_item_instance()) if holder == "player" else prop.to_item_instance()
    )
    custody.holder_items[holder][prop.id] = (inst, bucket)
    if not commit:
        return

    acc.validated_claimed_props.append(PropClaim(prop_id=prop.id, holder_id=holder))
    acc.claimed_props_by_holder.setdefault(holder, []).append(prop)
    if holder == "player":
        if bucket == "equipped":
            acc.player_claimed_prop_equipped_ids.add(prop.id)
            _record_label(acc.player_delta_labels, "equipped", prop.name)
        _record_label(acc.player_delta_labels, "obtained", prop.name)
    else:
        if bucket == "equipped":
            acc.npc_claimed_prop_equipped_ids.setdefault(holder, set()).add(prop.id)
            _record_npc_label(acc, holder, "items_equipped", prop.name)
        _record_npc_label(acc, holder, "items_obtained", prop.name)


def _step_drop_or_consume(
    ctx: ClerkTurnContext,
    custody: CustodyState,
    acc: _SimAccumulator,
    op: InventoryOperationSpec,
    *,
    commit: bool,
    issues: InventoryPreviewIssues,
) -> None:
    holder = normalize_holder_id(op.holder_id, custody, ctx)
    if holder is None:
        issues.invalid_reasons.append(f"{op.op} rejected: invalid holder={op.holder_id!r}")
        return
    resolved = _resolve_held_item(custody, holder, op.item_id, op.name)
    if resolved is None:
        issues.invalid_reasons.append(f"{op.op} rejected: holder '{holder}' does not hold '{op.item_id}'")
        return
    item, _ = resolved
    if item.id in acc.ended_item_ids:
        issues.invalid_reasons.append(f"{op.op} rejected: custody already ended for '{item.id}'")
        return
    if "permanent" in item.flags:
        acc.arbitration_notes.append(f"Permanent lock: kept '{item.name}' on {custody.holder_names.get(holder, holder)}.")
        return

    custody.holder_items[holder].pop(item.id, None)
    acc.ended_item_ids.add(item.id)
    if not commit:
        return

    if item.id in acc.start_held_by_holder.get(holder, set()):
        if op.op == "drop":
            acc.transferred_out_ids.setdefault(holder, set()).add(item.id)
        else:
            acc.consumed_ids.setdefault(holder, set()).add(item.id)
    else:
        _remove_transient_item_records(acc, holder, item.id)
        acc.transferred_in_items[holder] = [
            it for it in acc.transferred_in_items.get(holder, []) if it.id != item.id
        ]

    if op.op == "drop":
        drop_loc_id = ctx.new_location_id or ctx.active_location.id
        transfer_idx = len(acc.validated_item_transfers)
        acc.validated_item_transfers.append(
            ResolvedItemTransfer(
                item_id=item.id,
                item_name=item.name,
                from_holder_id=holder,
                from_holder_name=custody.holder_names.get(holder, holder),
                to_holder_id="location",
                to_holder_name=_resolve_location_name(ctx, drop_loc_id),
            )
        )
        acc.pending_location_drops.append(
            PendingLocationDrop(
                transfer_index=transfer_idx,
                from_holder_id=holder,
                from_holder_name=custody.holder_names.get(holder, holder),
                item=_to_npc_item_full(item),
            )
        )
        if holder == "player":
            _record_label(acc.player_delta_labels, "removed", item.name)
        else:
            _record_npc_label(acc, holder, "items_removed", item.name)
    else:
        if holder == "player":
            _record_label(acc.player_delta_labels, "consumed", item.name)
        else:
            _record_npc_label(acc, holder, "items_consumed", item.name)


def _step_equip_or_unequip(
    ctx: ClerkTurnContext,
    custody: CustodyState,
    acc: _SimAccumulator,
    op: InventoryOperationSpec,
    *,
    commit: bool,
    issues: InventoryPreviewIssues,
) -> None:
    holder = normalize_holder_id(op.holder_id, custody, ctx)
    if holder is None:
        issues.invalid_reasons.append(f"{op.op} rejected: invalid holder={op.holder_id!r}")
        return
    resolved = _resolve_held_item(custody, holder, op.item_id, op.name)
    if resolved is None:
        issues.invalid_reasons.append(f"{op.op} rejected: holder '{holder}' does not hold '{op.item_id}'")
        return
    item, cur_bucket = resolved
    target_bucket: Literal["equipped", "inventory"] = "equipped" if op.op == "equip" else "inventory"
    if cur_bucket == target_bucket:
        return
    custody.holder_items[holder][item.id] = (item, target_bucket)
    if not commit:
        return

    if op.op == "equip":
        acc.equip_ids.setdefault(holder, set()).add(item.id)
        acc.unequip_ids.setdefault(holder, set()).discard(item.id)
        if holder == "player":
            _record_label(acc.player_delta_labels, "equipped", item.name)
        else:
            _record_npc_label(acc, holder, "items_equipped", item.name)
    else:
        acc.unequip_ids.setdefault(holder, set()).add(item.id)
        acc.equip_ids.setdefault(holder, set()).discard(item.id)
        if holder == "player":
            _record_label(acc.player_delta_labels, "unequipped", item.name)
        else:
            _record_npc_label(acc, holder, "items_unequipped", item.name)


def _step_acquire_new(
    ctx: ClerkTurnContext,
    custody: CustodyState,
    acc: _SimAccumulator,
    op: InventoryOperationSpec,
    *,
    commit: bool,
    issues: InventoryPreviewIssues,
) -> None:
    holder = normalize_holder_id(op.holder_id, custody, ctx)
    clean_name = clean_equipped_display_label(op.name or "")
    if holder is None or not clean_name:
        issues.invalid_reasons.append(f"acquire_new rejected: holder={op.holder_id!r} name={op.name!r}")
        return
    if _holder_has_item_name(custody, holder, "", clean_name):
        issues.invalid_reasons.append(f"acquire_new rejected: '{holder}' already holds '{clean_name}'")
        return

    if not op.distinct:
        for other_h, items_map in custody.holder_items.items():
            for existing_it, _ in items_map.values():
                if other_h != holder and "permanent" in existing_it.flags:
                    continue
                if items_near_duplicate(clean_name, existing_it.name):
                    issues.collision_notes.append(
                        f"acquire_new '{clean_name}' for '{holder}' closely matches held item '{existing_it.name}' "
                        f"(item_id='{existing_it.id}' on holder='{other_h}')"
                    )
                    if commit:
                        logger.warning(
                            "Inventory clerk blocked unconfirmed duplicate acquire_new=%s matching item_id=%s",
                            sanitize_log_value(clean_name),
                            sanitize_log_value(existing_it.id),
                        )
                        return
        for prop in acc.claimed_props_remaining.values():
            if items_near_duplicate(clean_name, prop.name):
                issues.collision_notes.append(
                    f"acquire_new '{clean_name}' for '{holder}' closely matches room prop '{prop.name}' "
                    f"(prop_id='{prop.id}')"
                )
                if commit:
                    logger.warning(
                        "Inventory clerk blocked unconfirmed duplicate acquire_new=%s matching prop_id=%s",
                        sanitize_log_value(clean_name),
                        sanitize_log_value(prop.id),
                    )
                    return

    det_id = _deterministic_new_item_id(ctx.completed_turn.id, holder, clean_name)
    bucket: Literal["equipped", "inventory"] = "equipped" if op.bucket == "equipped" else "inventory"
    note_str = " ".join((op.note or "").strip().split())[:240]
    whispers_map = getattr(ctx.decomposed_msg, "whispers_by_character_id", None) or {}
    whisper_targets = list(whispers_map.keys())
    is_whisper_only = bool(whisper_targets) and not (
        getattr(ctx.decomposed_msg, "public_text", "") or ""
    ).strip()
    is_secret = (
        holder == "player"
        and not ctx.is_narrator_turn
        and is_whisper_only
        and len(whisper_targets) == 1
    )
    new_item: ItemInstance | PersonaItemInstance
    if holder == "player":
        new_item = PersonaItemInstance(
            id=det_id,
            name=clean_name,
            note=note_str,
            flags=[],
            is_secret=is_secret,
            trigger_keywords=[clean_name.lower()],
        )
    else:
        new_item = ItemInstance(
            id=det_id,
            name=clean_name,
            note=note_str,
            flags=[],
            is_secret=False,
            trigger_keywords=[clean_name.lower()],
        )

    custody.holder_items[holder][det_id] = (new_item, bucket)
    if not commit:
        return

    if is_secret:
        acc.whisper_unlocks.append((whisper_targets[0], det_id, clean_name))
    if bucket == "equipped":
        acc.acquired_equipped.setdefault(holder, []).append(new_item)
        if holder == "player":
            _record_label(acc.player_delta_labels, "equipped", clean_name)
        else:
            _record_npc_label(acc, holder, "items_equipped", clean_name)
    else:
        acc.acquired_inventory.setdefault(holder, []).append(new_item)

    if holder == "player":
        _record_label(acc.player_delta_labels, "obtained", clean_name)
    else:
        _record_npc_label(acc, holder, "items_obtained", clean_name)


def _simulate_inventory_ops(
    ctx: ClerkTurnContext,
    ops: list[InventoryOperationSpec],
    *,
    commit: bool,
) -> tuple[InventoryPreviewIssues, _SimAccumulator]:
    custody = collect_custody_state(ctx)
    acc = _SimAccumulator(
        claimed_props_remaining={p.id: p for p in ctx.visible_room_props},
        start_held_by_holder={h: set(items.keys()) for h, items in custody.holder_items.items()},
    )
    issues = InventoryPreviewIssues()

    for op in ops:
        if op.op == "transfer":
            _step_transfer(ctx, custody, acc, op, commit=commit, issues=issues)
        elif op.op == "claim_prop":
            _step_claim_prop(ctx, custody, acc, op, commit=commit, issues=issues)
        elif op.op in ("drop", "consume"):
            _step_drop_or_consume(ctx, custody, acc, op, commit=commit, issues=issues)
        elif op.op in ("equip", "unequip"):
            _step_equip_or_unequip(ctx, custody, acc, op, commit=commit, issues=issues)
        elif op.op == "acquire_new":
            _step_acquire_new(ctx, custody, acc, op, commit=commit, issues=issues)

    if not commit and issues.invalid_reasons:
        for reason in issues.invalid_reasons:
            logger.warning("Inventory clerk preview warning: %s", sanitize_log_value(reason))
    return issues, acc


def preview_inventory_ops_for_retry(
    ctx: ClerkTurnContext, ops: list[InventoryOperationSpec]
) -> InventoryPreviewIssues:
    """Validate candidate operations and detect near-duplicate collisions without mutating ctx."""
    issues, _ = _simulate_inventory_ops(ctx, ops, commit=False)
    return issues


def reconcile_inventory_clerk_into_context(ctx: ClerkTurnContext) -> None:
    """Commit Step-2 InventoryClerkDelta ops into Stage 2/4 context buckets & NPC deltas."""
    ctx.dropped_item_props = []
    _, acc = _simulate_inventory_ops(ctx, list(ctx.inventory_clerk_ops), commit=True)

    ctx.validated_claimed_props = acc.validated_claimed_props
    ctx.claimed_props_by_holder = acc.claimed_props_by_holder
    ctx.player_claimed_prop_equipped_ids = acc.player_claimed_prop_equipped_ids
    ctx.npc_claimed_prop_equipped_ids = acc.npc_claimed_prop_equipped_ids

    ctx.validated_item_transfers = acc.validated_item_transfers
    ctx.pending_location_drops = acc.pending_location_drops
    ctx.transferred_out_ids_by_holder = acc.transferred_out_ids
    ctx.transferred_in_items_by_holder = acc.transferred_in_items
    ctx.whisper_secret_player_unlocks = list(
        dict.fromkeys([*ctx.whisper_secret_player_unlocks, *acc.whisper_unlocks])
    )
    if acc.arbitration_notes:
        ctx.arbitration_notes.extend(acc.arbitration_notes)
    ctx.seized_from_me_by_holder = acc.seized_from_me

    ctx.player_consumed_item_ids = set(acc.consumed_ids.get("player", set()))
    ctx.player_acquired_inventory_items = [
        _to_persona_item_full(it) for it in acc.acquired_inventory.get("player", [])
    ]
    ctx.player_acquired_equipped_items = [
        _to_persona_item_full(it) for it in acc.acquired_equipped.get("player", [])
    ]
    ctx.player_equip_item_ids = set(acc.equip_ids.get("player", set()))
    ctx.player_unequip_item_ids = set(acc.unequip_ids.get("player", set()))

    ctx.player_items_equipped = list(acc.player_delta_labels.get("equipped", []))
    ctx.player_items_unequipped = list(acc.player_delta_labels.get("unequipped", []))
    ctx.player_items_obtained = list(acc.player_delta_labels.get("obtained", []))
    ctx.player_items_removed = list(acc.player_delta_labels.get("removed", []))
    ctx.player_items_consumed = list(acc.player_delta_labels.get("consumed", []))

    ctx.npc_consumed_ids_by_char = {k: v for k, v in acc.consumed_ids.items() if k != "player"}
    ctx.npc_acquired_inventory_by_char = {
        k: [_to_npc_item_full(it) for it in v] for k, v in acc.acquired_inventory.items() if k != "player"
    }
    ctx.npc_acquired_equipped_by_char = {
        k: [_to_npc_item_full(it) for it in v] for k, v in acc.acquired_equipped.items() if k != "player"
    }
    ctx.npc_equip_ids_by_char = {k: v for k, v in acc.equip_ids.items() if k != "player"}
    ctx.npc_unequip_ids_by_char = {k: v for k, v in acc.unequip_ids.items() if k != "player"}

    for cid in set(ctx.char_deltas.keys()) | set(acc.npc_delta_labels.keys()):
        labels = acc.npc_delta_labels.get(cid, {})
        base_delta = ctx.char_deltas.get(cid) or CharacterAgentDelta()
        ctx.char_deltas[cid] = base_delta.model_copy(
            update={
                "items_equipped": labels.get("items_equipped", []),
                "items_unequipped": labels.get("items_unequipped", []),
                "items_obtained": labels.get("items_obtained", []),
                "items_removed": labels.get("items_removed", []),
                "items_consumed": labels.get("items_consumed", []),
            }
        )


def apply_npc_inventory_clerk_ops(
    ctx: ClerkTurnContext,
    char_id: str,
    prev_equipped: list[ItemInstance],
    prev_inventory: list[ItemInstance],
) -> tuple[list[ItemInstance], list[ItemInstance]]:
    """Apply single-owner reconciled Step-2 inventory operations to one NPC's snapshot."""
    if ctx.is_narrator_turn or ctx.is_static_describe:
        return list(prev_equipped), list(prev_inventory)

    removed_ids = set(ctx.transferred_out_ids_by_holder.get(char_id, set())) | set(
        ctx.npc_consumed_ids_by_char.get(char_id, set())
    )
    next_eq = [
        _to_npc_item_full(it)
        for it in prev_equipped
        if "permanent" in it.flags or it.id not in removed_ids
    ]
    next_inv = [
        _to_npc_item_full(it)
        for it in prev_inventory
        if "permanent" in it.flags or it.id not in removed_ids
    ]

    def _append_unique(target: list[ItemInstance], candidate: ItemInstance) -> None:
        cand_key = normalize_item_key(candidate.name)
        if all(
            it.id != candidate.id and (not cand_key or normalize_item_key(it.name) != cand_key)
            for it in [*next_eq, *next_inv]
        ):
            target.append(candidate)

    for raw_in in ctx.transferred_in_items_by_holder.get(char_id, ()):
        _append_unique(next_inv, _to_npc_item_full(raw_in))

    eq_prop_ids = ctx.npc_claimed_prop_equipped_ids.get(char_id, set())
    for claimed_prop in ctx.claimed_props_by_holder.get(char_id, ()):
        prop_item = claimed_prop.to_item_instance()
        _append_unique(next_eq if claimed_prop.id in eq_prop_ids else next_inv, prop_item)

    for acq_inv in ctx.npc_acquired_inventory_by_char.get(char_id, ()):
        _append_unique(next_inv, _to_npc_item_full(acq_inv))
    for acq_eq in ctx.npc_acquired_equipped_by_char.get(char_id, ()):
        _append_unique(next_eq, _to_npc_item_full(acq_eq))

    req_equip = set(ctx.npc_equip_ids_by_char.get(char_id, set()))
    req_unequip = set(ctx.npc_unequip_ids_by_char.get(char_id, set()))
    if req_equip or req_unequip:
        final_eq: list[ItemInstance] = []
        final_inv: list[ItemInstance] = []
        for it in next_eq:
            if it.id in req_unequip and it.id not in req_equip:
                final_inv.append(it)
            else:
                final_eq.append(it)
        for it in next_inv:
            if it.id in req_equip:
                final_eq.append(it)
            else:
                final_inv.append(it)
        return final_eq, final_inv

    return next_eq, next_inv
