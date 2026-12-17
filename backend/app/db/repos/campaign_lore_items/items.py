"""Campaign character/persona inventory item equip/add/update/remove mixin."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any
import uuid

from app.db.repos.base import UNSET, _validate_world_artifact_lore_id
from app.db.repos.spatial_access_helpers import (
    validate_campaign_spatial_link_overrides_conn,
    walk_campaign_branch_turn_ids_conn,
)
from app.schemas.character import (
    ItemFlag,
    ItemInstance,
    VALID_ITEM_FLAGS,
    coerce_item_list,
    dump_items_json,
    normalize_item_key,
    sanitize_character_markup,
    strip_item_location_affixes,
)
from app.schemas.party import MovementLinkOverride
from app.schemas.turn import CampaignStateBundle


class CampaignItemsMixin:
    """Atomic leaf-turn item equip/unequip/add/update/remove operations."""

    @staticmethod
    def _find_item_idx(
        items: list[ItemInstance],
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
    ) -> int | None:
        if clean_item_id:
            for idx, it in enumerate(items):
                if it.id == clean_item_id:
                    return idx
        if clean_target:
            for idx, it in enumerate(items):
                if it.name.strip().lower() == raw_item_low or normalize_item_key(it.name) == target_key:
                    return idx
        return None

    @staticmethod
    def _resolve_equip_item_metadata_conn(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        base_item: ItemInstance | None,
        note: str | None | Any,
        flags: list[ItemFlag] | None | Any,
        lore_id: str | None | Any,
    ) -> tuple[str, list[ItemFlag], str | None]:
        """Normalize note/flags/lore_id and validate world artifact lore references."""
        base_note = base_item.note if base_item else ""
        base_flags: list[ItemFlag] = list(base_item.flags) if base_item else []
        base_lore = base_item.lore_id if base_item else None
        next_note = (
            base_note if note is UNSET else re.sub(r"\s+", " ", (note or "").strip())[:300]
        )
        if flags is UNSET and lore_id is UNSET:
            return next_note, base_flags, base_lore

        if flags is not UNSET:
            dedup_flags: list[ItemFlag] = []
            for f in flags or []:
                if f in VALID_ITEM_FLAGS and f not in dedup_flags:
                    dedup_flags.append(f)
            if "artifact" in dedup_flags:
                eff_lore = ((lore_id or "").strip() or None) if lore_id is not UNSET else base_lore
                if not eff_lore:
                    raise ValueError(
                        "Flag 'artifact' requires linking a valid world artifact lore entry."
                    )
            else:
                if lore_id is not UNSET and (lore_id or "").strip():
                    eff_lore = (lore_id or "").strip()
                    dedup_flags.append("artifact")
                else:
                    eff_lore = None
            next_flags = dedup_flags
            next_lore = eff_lore
        else:
            eff_lore = (lore_id or "").strip() or None
            next_flags = [f for f in base_flags if f != "artifact"]
            if eff_lore:
                next_flags.append("artifact")
            next_lore = eff_lore

        if next_lore:
            _validate_world_artifact_lore_id(conn, world_id, next_lore)
        return next_note, next_flags, next_lore

    @classmethod
    def _move_item_between_buckets(
        cls,
        src: list[ItemInstance],
        dst: list[ItemInstance],
        *,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
    ) -> None:
        idx = cls._find_item_idx(src, clean_item_id, clean_target, raw_item_low, target_key)
        if idx is not None:
            moved = src.pop(idx)
            cleaned_label = strip_item_location_affixes(moved.name) or moved.name
            moved_clean = moved.model_copy(update={"name": cleaned_label[:160]})
            moved_key = normalize_item_key(moved_clean.name)
            existing_idx = next(
                (
                    i
                    for i, dst_it in enumerate(dst)
                    if dst_it.id == moved_clean.id or normalize_item_key(dst_it.name) == moved_key
                ),
                None,
            )
            if existing_idx is None:
                dst.append(moved_clean)
            else:
                ex = dst[existing_idx]
                if (
                    moved_clean.note
                    or moved_clean.directives
                    or moved_clean.flags
                    or moved_clean.lore_id
                    or moved_clean.unlocks_links
                ) and not (
                    ex.note or ex.directives or ex.flags or ex.lore_id or ex.unlocks_links
                ):
                    dst[existing_idx] = moved_clean
        elif clean_target:
            if not any(normalize_item_key(dst_it.name) == target_key for dst_it in dst):
                dst.append(ItemInstance(name=clean_target[:160]))

    @classmethod
    def _apply_item_action_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        leaf_turn_id: str,
        unlock_lore: bool,
        equipped: list[ItemInstance],
        inventory: list[ItemInstance],
        action: str,
        target: str | None,
        item: str,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
        target_char_id: str,
        new_name: str | None | Any,
        note: str | None | Any,
        directives: str | None | Any,
        flags: list[ItemFlag] | None | Any,
        lore_id: str | None | Any,
        unlocks_links: list[MovementLinkOverride] | None | Any,
    ) -> tuple[list[ItemInstance], list[ItemInstance], tuple[ItemInstance, ItemInstance] | None]:
        """Mutate equipped/inventory lists for equip/unequip/remove/add/update."""
        parent_backfill_target: tuple[ItemInstance, ItemInstance] | None = None
        validated_unlocks: list[MovementLinkOverride] | Any = UNSET
        if action in ("add", "update") and unlocks_links is not UNSET:
            valid_turn_ids = walk_campaign_branch_turn_ids_conn(
                conn, campaign_id=campaign_id, leaf_turn_id=leaf_turn_id
            )
            validated_unlocks = validate_campaign_spatial_link_overrides_conn(
                conn,
                world_id=world_id,
                valid_turn_ids=valid_turn_ids,
                links=list(unlocks_links or ()),
                unlock_lore=unlock_lore,
                leaf_turn_id=leaf_turn_id,
                max_items=32,
            )
        if action == "equip":
            cls._move_item_between_buckets(
                inventory, equipped, clean_item_id=clean_item_id, clean_target=clean_target,
                raw_item_low=raw_item_low, target_key=target_key,
            )
        elif action == "unequip":
            cls._move_item_between_buckets(
                equipped, inventory, clean_item_id=clean_item_id, clean_target=clean_target,
                raw_item_low=raw_item_low, target_key=target_key,
            )
        elif action == "remove":
            if clean_item_id:
                new_eq = [eq for eq in equipped if eq.id != clean_item_id]
                new_inv = [it for it in inventory if it.id != clean_item_id]
                if len(new_eq) == len(equipped) and len(new_inv) == len(inventory) and clean_target:
                    equipped = [
                        eq for eq in equipped
                        if normalize_item_key(eq.name) != target_key and eq.name.strip().lower() != raw_item_low
                    ]
                    inventory = [
                        it for it in inventory
                        if normalize_item_key(it.name) != target_key and it.name.strip().lower() != raw_item_low
                    ]
                else:
                    equipped, inventory = new_eq, new_inv
            else:
                equipped = [
                    eq for eq in equipped
                    if normalize_item_key(eq.name) != target_key and eq.name.strip().lower() != raw_item_low
                ]
                inventory = [
                    it for it in inventory
                    if normalize_item_key(it.name) != target_key and it.name.strip().lower() != raw_item_low
                ]
        elif action == "add":
            if not clean_target:
                raise ValueError("Item name cannot be empty.")
            next_note, next_flags, next_lore = cls._resolve_equip_item_metadata_conn(
                conn, world_id=world_id, base_item=None, note=note, flags=flags, lore_id=lore_id
            )
            next_links = [] if validated_unlocks is UNSET else list(validated_unlocks)
            next_directives = (
                ""
                if directives is UNSET
                else sanitize_character_markup(str(directives or "").strip(), single_line=True)[:300]
            )
            new_inst = ItemInstance(
                name=clean_target[:160],
                note=next_note,
                directives=next_directives,
                flags=next_flags,
                lore_id=next_lore,
                unlocks_links=next_links,
            )
            taken_ids = {x.id for x in [*equipped, *inventory]}
            if new_inst.id in taken_ids:
                new_inst = new_inst.model_copy(update={"id": f"{new_inst.id}_{uuid.uuid4().hex[:6]}"})
            dest = equipped if target == "equipped" else inventory
            if not any(normalize_item_key(it.name) == target_key for it in dest):
                dest.append(new_inst)
        elif action == "update":
            search_order = (
                [equipped, inventory] if target != "inventory" else [inventory, equipped]
            )
            found_bucket: list[ItemInstance] | None = None
            found_idx: int | None = None
            for bucket in search_order:
                idx = cls._find_item_idx(bucket, clean_item_id, clean_target, raw_item_low, target_key)
                if idx is not None:
                    found_bucket, found_idx = bucket, idx
                    break
            if found_bucket is None or found_idx is None:
                raise ValueError(
                    f"Item '{item or clean_item_id}' not found on character '{target_char_id}'."
                )
            base_item = found_bucket[found_idx]
            updated_label = base_item.name
            if new_name is not UNSET and new_name is not None:
                cleaned_new = strip_item_location_affixes(str(new_name))[:160]
                if not cleaned_new:
                    raise ValueError("Item name cannot be empty.")
                updated_label = cleaned_new
            next_note, next_flags, next_lore = cls._resolve_equip_item_metadata_conn(
                conn, world_id=world_id, base_item=base_item, note=note, flags=flags, lore_id=lore_id
            )
            next_links = (
                list(base_item.unlocks_links)
                if validated_unlocks is UNSET
                else list(validated_unlocks)
            )
            next_directives = (
                base_item.directives
                if directives is UNSET
                else sanitize_character_markup(str(directives or "").strip(), single_line=True)[:300]
            )
            updated_item = base_item.model_copy(
                update={
                    "name": updated_label,
                    "note": next_note,
                    "directives": next_directives,
                    "flags": next_flags,
                    "lore_id": next_lore,
                    "unlocks_links": next_links,
                }
            )
            found_bucket[found_idx] = updated_item
            parent_backfill_target = (base_item, updated_item)
        return equipped, inventory, parent_backfill_target

    @staticmethod
    def _backfill_parent_item_metadata_conn(
        conn: sqlite3.Connection,
        *,
        parent_turn_id: str | None,
        target_char_id: str,
        parent_backfill_target: tuple[ItemInstance, ItemInstance] | None,
    ) -> None:
        """Immediate-parent blank-metadata backfill so Swipe / Delete-Last-Turn retains item metadata."""
        if (
            parent_backfill_target is None
            or not parent_turn_id
            or not (
                parent_backfill_target[1].note
                or parent_backfill_target[1].directives
                or parent_backfill_target[1].flags
                or parent_backfill_target[1].lore_id
                or parent_backfill_target[1].unlocks_links
            )
        ):
            return
        orig_it, upd_it = parent_backfill_target
        p_row = conn.execute(
            "SELECT equipped_json, inventory_json FROM character_states WHERE turn_id = ? AND character_id = ?",
            (parent_turn_id, target_char_id),
        ).fetchone()
        if not p_row:
            return
        p_eq = coerce_item_list(json.loads(p_row["equipped_json"] or "[]"))
        p_inv = coerce_item_list(json.loads(p_row["inventory_json"] or "[]"))
        orig_key = normalize_item_key(orig_it.name)
        parent_changed = False
        for p_bucket in (p_eq, p_inv):
            for i, p_it in enumerate(p_bucket):
                if p_it.id == orig_it.id or normalize_item_key(p_it.name) == orig_key:
                    if not p_it.note and not p_it.directives and not p_it.flags and p_it.lore_id is None and not p_it.unlocks_links:
                        p_bucket[i] = p_it.model_copy(
                            update={
                                "id": upd_it.id,
                                "note": upd_it.note,
                                "directives": upd_it.directives,
                                "flags": list(upd_it.flags),
                                "lore_id": upd_it.lore_id,
                                "unlocks_links": [ov.model_copy() for ov in upd_it.unlocks_links],
                            }
                        )
                        parent_changed = True
                    break
            if parent_changed:
                break
        if parent_changed:
            conn.execute(
                """
                UPDATE character_states
                SET equipped_json = ?, inventory_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (dump_items_json(p_eq), dump_items_json(p_inv), parent_turn_id, target_char_id),
            )

    def toggle_campaign_item_equip(
        self,
        campaign_id: str,
        *,
        item: str = "",
        item_id: str | None = None,
        action: str,  # "equip" | "unequip" | "remove" | "add" | "update"
        target: str | None = None,  # "equipped" | "inventory"
        character_id: str | None = None,
        new_name: str | None | Any = UNSET,
        note: str | None | Any = UNSET,
        directives: str | None | Any = UNSET,
        flags: list[ItemFlag] | None | Any = UNSET,
        lore_id: str | None | Any = UNSET,
        unlocks_links: list[MovementLinkOverride] | None | Any = UNSET,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Equip, unequip, remove, add, or update an item on the active leaf turn (atomic BEGIN IMMEDIATE)."""
        if action not in ("equip", "unequip", "remove", "add", "update"):
            raise ValueError(
                f"Invalid item equip action '{action}'. Must be 'equip', 'unequip', 'remove', 'add', or 'update'."
            )
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        clean_item_id = (item_id or "").strip() or None
        raw_item_low = (item or "").strip().lower()
        clean_target = strip_item_location_affixes(item)
        target_key = normalize_item_key(clean_target) if clean_target else ""
        if not clean_item_id and not clean_target:
            raise ValueError("An item name or item_id is required.")

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            camp_row = conn.execute(
                "SELECT active_leaf_turn_id FROM campaigns WHERE id = ?", (campaign_id,)
            ).fetchone()
            leaf_turn_id = camp_row["active_leaf_turn_id"] if camp_row else campaign.active_leaf_turn_id
            if not leaf_turn_id:
                raise ValueError(f"Campaign '{campaign_id}' has no active turn")
            turn_row = conn.execute(
                "SELECT id, parent_turn_id, actor_id FROM turn_nodes WHERE id = ?", (leaf_turn_id,)
            ).fetchone()
            if not turn_row:
                raise KeyError(f"Turn '{leaf_turn_id}' not found")

            turn_actor = turn_row["actor_id"]
            default_actor = (
                turn_actor
                if turn_actor and turn_actor not in ("__narrator__", "__arrival__", "__solo__", "__fast_travel__")
                else campaign.character_id
            )
            target_char_id = character_id or default_actor or campaign.character_id
            if not target_char_id:
                raise ValueError("No target character specified or active for this campaign.")
            cs_row = conn.execute(
                "SELECT equipped_json, inventory_json FROM character_states WHERE turn_id = ? AND character_id = ?",
                (leaf_turn_id, target_char_id),
            ).fetchone()
            if not cs_row:
                raise ValueError(
                    f"Character '{target_char_id}' has no state at active turn '{leaf_turn_id}'."
                )

            equipped = coerce_item_list(json.loads(cs_row["equipped_json"] or "[]"))
            inventory = coerce_item_list(json.loads(cs_row["inventory_json"] or "[]"))
            equipped, inventory, parent_backfill_target = self._apply_item_action_conn(
                conn,
                campaign_id=campaign_id,
                world_id=campaign.world_id,
                leaf_turn_id=leaf_turn_id,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                equipped=equipped,
                inventory=inventory,
                action=action,
                target=target,
                item=item,
                clean_item_id=clean_item_id,
                clean_target=clean_target,
                raw_item_low=raw_item_low,
                target_key=target_key,
                target_char_id=target_char_id,
                new_name=new_name,
                note=note,
                directives=directives,
                flags=flags,
                lore_id=lore_id,
                unlocks_links=unlocks_links,
            )
            conn.execute(
                """
                UPDATE character_states
                SET equipped_json = ?, inventory_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (dump_items_json(equipped), dump_items_json(inventory), leaf_turn_id, target_char_id),
            )
            self._backfill_parent_item_metadata_conn(
                conn,
                parent_turn_id=turn_row["parent_turn_id"],
                target_char_id=target_char_id,
                parent_backfill_target=parent_backfill_target,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
