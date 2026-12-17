"""Campaign player persona inventory item add/equip/unequip/update/remove mixin."""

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
from app.errors import DomainConflictError
from app.schemas.character import (
    ItemFlag,
    VALID_ITEM_FLAGS,
    normalize_item_key,
    sanitize_character_markup,
    strip_item_location_affixes,
)
from app.schemas.party import MovementLinkOverride
from app.schemas.persona import (
    PersonaItemInstance,
    PersonaRecord,
    normalize_persona_item_key,
)
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.turn import CampaignStateBundle


class DuplicatePersonaItemError(DomainConflictError):
    """Raised when adding a persona item whose normalized name already exists in the target bucket."""

    default_detail = "An item with that name already exists in that section."


class CampaignPersonaItemsMixin:
    """Atomic leaf-turn player persona item add/equip/unequip/update/remove operations."""

    @staticmethod
    def _persona_item_find_idx(
        items: list[PersonaItemInstance],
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
                if (
                    it.name.strip().lower() == raw_item_low
                    or normalize_item_key(it.name) == target_key
                ):
                    return idx
        return None

    @staticmethod
    def _persona_item_validate_branch_artifact(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        valid_turn_ids: set[str],
        lore_id: str,
    ) -> None:
        _validate_world_artifact_lore_id(conn, world_id, lore_id)
        row = conn.execute(
            """
            SELECT campaign_id, created_at_turn_id
            FROM lore_nodes
            WHERE id = ?
            """,
            (lore_id,),
        ).fetchone()
        if not row:
            raise ValueError(
                f"Lore entry '{lore_id}' is not a valid world-level 'artifact' lore entry for world '{world_id}'."
            )
        row_camp = row["campaign_id"]
        row_turn = row["created_at_turn_id"]
        if row_camp is not None and row_camp != campaign_id:
            raise ValueError(
                f"Artifact lore entry '{lore_id}' belongs to a different campaign."
            )
        if row_turn is not None and row_turn not in valid_turn_ids:
            raise ValueError(
                f"Artifact lore entry '{lore_id}' does not exist on the active campaign branch."
            )
        tomb_rows = conn.execute(
            """
            SELECT turn_id
            FROM campaign_lore_tombstones
            WHERE campaign_id = ? AND lore_id = ?
            """,
            (campaign_id, lore_id),
        ).fetchall()
        for tr in tomb_rows:
            if tr["turn_id"] is None or tr["turn_id"] in valid_turn_ids:
                raise ValueError(
                    f"Artifact lore entry '{lore_id}' has been removed on the active campaign branch."
                )

    @classmethod
    def _persona_item_resolve_metadata_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        valid_turn_ids: set[str],
        base_item: PersonaItemInstance | None,
        note: str | None | Any,
        flags: list[ItemFlag] | None | Any,
        lore_id: str | None | Any,
    ) -> tuple[str, list[ItemFlag], str | None]:
        base_note = base_item.note if base_item else ""
        base_flags: list[ItemFlag] = list(base_item.flags) if base_item else []
        base_lore = base_item.lore_id if base_item else None
        next_note = (
            base_note
            if note is UNSET
            else re.sub(r"\s+", " ", (note or "").strip())[:300]
        )
        if flags is UNSET and lore_id is UNSET:
            return next_note, base_flags, base_lore

        if flags is not UNSET:
            dedup_flags: list[ItemFlag] = []
            for f in flags or []:
                if f in VALID_ITEM_FLAGS and f not in dedup_flags:
                    dedup_flags.append(f)
            if "artifact" in dedup_flags:
                eff_lore = (
                    ((lore_id or "").strip() or None)
                    if lore_id is not UNSET
                    else base_lore
                )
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
            cls._persona_item_validate_branch_artifact(
                conn,
                campaign_id=campaign_id,
                world_id=world_id,
                valid_turn_ids=valid_turn_ids,
                lore_id=next_lore,
            )
        return next_note, next_flags, next_lore

    @staticmethod
    def _persona_item_normalize_keywords(
        raw_keywords: list[str] | None | Any,
        *,
        fallback_name: str,
    ) -> list[str]:
        if not isinstance(raw_keywords, list):
            return [fallback_name.strip().lower()] if fallback_name.strip() else []
        out: list[str] = []
        for kw in raw_keywords:
            clean = str(kw).strip().lower()
            if clean and clean not in out:
                out.append(clean)
        return out

    @classmethod
    def _persona_item_move_bucket(
        cls,
        src: list[PersonaItemInstance],
        dst: list[PersonaItemInstance],
        *,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
        next_is_secret: bool,
    ) -> None:
        if clean_item_id:
            idx = cls._persona_item_find_idx(src, clean_item_id, "", "", "")
            if idx is None:
                return
        else:
            idx = cls._persona_item_find_idx(
                src, None, clean_target, raw_item_low, target_key
            )
        if idx is not None:
            moved = src.pop(idx)
            cleaned_label = strip_item_location_affixes(moved.name) or moved.name
            moved_clean = moved.model_copy(
                update={
                    "name": cleaned_label[:160],
                    "is_secret": next_is_secret,
                }
            )
            moved_key = normalize_item_key(moved_clean.name)
            existing_idx = next(
                (
                    i
                    for i, dst_it in enumerate(dst)
                    if dst_it.id == moved_clean.id
                    or (not clean_item_id and normalize_item_key(dst_it.name) == moved_key)
                ),
                None,
            )
            if existing_idx is None:
                dst.append(moved_clean)
            else:
                dst[existing_idx] = moved_clean
        elif clean_target:
            if not any(normalize_item_key(dst_it.name) == target_key for dst_it in dst):
                dst.append(
                    PersonaItemInstance(
                        name=clean_target[:160],
                        is_secret=next_is_secret,
                        trigger_keywords=[clean_target[:160].lower()],
                    )
                )

    @classmethod
    def _persona_item_apply_action_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        leaf_turn_id: str,
        unlock_lore: bool,
        valid_turn_ids: set[str],
        equipped: list[PersonaItemInstance],
        inventory: list[PersonaItemInstance],
        action: str,
        target: str | None,
        item: str,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
        new_name: str | None | Any,
        note: str | None | Any,
        directives: str | None | Any,
        flags: list[ItemFlag] | None | Any,
        lore_id: str | None | Any,
        unlocks_links: list[MovementLinkOverride] | None | Any,
        is_secret: bool | None | Any,
        trigger_keywords: list[str] | None | Any,
    ) -> tuple[
        list[PersonaItemInstance],
        list[PersonaItemInstance],
        tuple[PersonaItemInstance, PersonaItemInstance] | None,
    ]:
        parent_backfill_target: tuple[PersonaItemInstance, PersonaItemInstance] | None = None
        validated_unlocks: list[MovementLinkOverride] | Any = UNSET
        if action in ("add", "update") and unlocks_links is not UNSET:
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
            cls._persona_item_move_bucket(
                inventory,
                equipped,
                clean_item_id=clean_item_id,
                clean_target=clean_target,
                raw_item_low=raw_item_low,
                target_key=target_key,
                next_is_secret=False,
            )
        elif action == "unequip":
            cls._persona_item_move_bucket(
                equipped,
                inventory,
                clean_item_id=clean_item_id,
                clean_target=clean_target,
                raw_item_low=raw_item_low,
                target_key=target_key,
                next_is_secret=True,
            )
        elif action == "remove":
            equipped, inventory = cls._persona_item_remove(
                equipped,
                inventory,
                clean_item_id=clean_item_id,
                clean_target=clean_target,
                raw_item_low=raw_item_low,
                target_key=target_key,
            )
        elif action == "add":
            cls._persona_item_add_conn(
                conn,
                campaign_id=campaign_id, world_id=world_id, valid_turn_ids=valid_turn_ids,
                equipped=equipped, inventory=inventory, target=target,
                clean_target=clean_target, target_key=target_key, note=note,
                directives=directives, flags=flags, lore_id=lore_id,
                unlocks_links=validated_unlocks, is_secret=is_secret,
                trigger_keywords=trigger_keywords,
            )
        elif action == "update":
            updated_pair = cls._persona_item_update_conn(
                conn,
                campaign_id=campaign_id, world_id=world_id, valid_turn_ids=valid_turn_ids,
                equipped=equipped, inventory=inventory, target=target, item=item,
                clean_item_id=clean_item_id, clean_target=clean_target,
                raw_item_low=raw_item_low, target_key=target_key,
                new_name=new_name, note=note, directives=directives,
                flags=flags, lore_id=lore_id, unlocks_links=validated_unlocks,
                is_secret=is_secret, trigger_keywords=trigger_keywords,
            )
            parent_backfill_target = updated_pair
        return equipped, inventory, parent_backfill_target

    @classmethod
    def _persona_item_add_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str, world_id: str, valid_turn_ids: set[str],
        equipped: list[PersonaItemInstance], inventory: list[PersonaItemInstance],
        target: str | None, clean_target: str, target_key: str,
        note: str | None | Any, directives: str | None | Any,
        flags: list[ItemFlag] | None | Any, lore_id: str | None | Any,
        unlocks_links: list[MovementLinkOverride] | Any,
        is_secret: bool | None | Any, trigger_keywords: list[str] | None | Any,
    ) -> None:
        if not clean_target:
            raise ValueError("Item name cannot be empty.")
        next_note, next_flags, next_lore = cls._persona_item_resolve_metadata_conn(
            conn, campaign_id=campaign_id, world_id=world_id,
            valid_turn_ids=valid_turn_ids, base_item=None,
            note=note, flags=flags, lore_id=lore_id,
        )
        eff_secret = (target != "equipped") if (is_secret is UNSET or is_secret is None) else bool(is_secret)
        eff_kws = (
            [clean_target[:160].lower()]
            if trigger_keywords is UNSET
            else (cls._persona_item_normalize_keywords(trigger_keywords, fallback_name=clean_target[:160]) or [clean_target[:160].lower()])
        )
        next_links = [] if unlocks_links is UNSET else list(unlocks_links)
        next_directives = (
            "" if directives is UNSET
            else sanitize_character_markup(str(directives or "").strip(), single_line=True)[:300]
        )
        new_inst = PersonaItemInstance(
            name=clean_target[:160], note=next_note, directives=next_directives,
            flags=next_flags, lore_id=next_lore, unlocks_links=next_links,
            is_secret=eff_secret, trigger_keywords=eff_kws,
        )
        taken_ids = {x.id for x in [*equipped, *inventory]}
        if new_inst.id in taken_ids:
            new_inst = new_inst.model_copy(update={"id": f"{new_inst.id}_{uuid.uuid4().hex[:6]}"})
        dest = equipped if target == "equipped" else inventory
        if any(normalize_item_key(it.name) == target_key for it in dest):
            section = "Equipped" if target == "equipped" else "Carried"
            raise DuplicatePersonaItemError(f"'{clean_target[:160]}' already exists in {section}.")
        dest.append(new_inst)

    @classmethod
    def _persona_item_remove(
        cls,
        equipped: list[PersonaItemInstance],
        inventory: list[PersonaItemInstance],
        *,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
    ) -> tuple[list[PersonaItemInstance], list[PersonaItemInstance]]:
        if clean_item_id:
            new_eq = [eq for eq in equipped if eq.id != clean_item_id]
            new_inv = [it for it in inventory if it.id != clean_item_id]
            if len(new_eq) < len(equipped) or len(new_inv) < len(inventory) or not clean_target:
                return new_eq, new_inv
        return (
            [
                eq
                for eq in equipped
                if normalize_item_key(eq.name) != target_key
                and eq.name.strip().lower() != raw_item_low
            ],
            [
                it
                for it in inventory
                if normalize_item_key(it.name) != target_key
                and it.name.strip().lower() != raw_item_low
            ],
        )

    @classmethod
    def _persona_item_update_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        valid_turn_ids: set[str],
        equipped: list[PersonaItemInstance],
        inventory: list[PersonaItemInstance],
        target: str | None,
        item: str,
        clean_item_id: str | None,
        clean_target: str,
        raw_item_low: str,
        target_key: str,
        new_name: str | None | Any,
        note: str | None | Any,
        directives: str | None | Any,
        flags: list[ItemFlag] | None | Any,
        lore_id: str | None | Any,
        unlocks_links: list[MovementLinkOverride] | None | Any,
        is_secret: bool | None | Any,
        trigger_keywords: list[str] | None | Any,
    ) -> tuple[PersonaItemInstance, PersonaItemInstance]:
        search_order = (
            [equipped, inventory] if target != "inventory" else [inventory, equipped]
        )
        found_bucket: list[PersonaItemInstance] | None = None
        found_idx: int | None = None
        if clean_item_id:
            for bucket in search_order:
                idx = cls._persona_item_find_idx(bucket, clean_item_id, "", "", "")
                if idx is not None:
                    found_bucket, found_idx = bucket, idx
                    break
        else:
            for bucket in search_order:
                idx = cls._persona_item_find_idx(
                    bucket, None, clean_target, raw_item_low, target_key
                )
                if idx is not None:
                    found_bucket, found_idx = bucket, idx
                    break
        if found_bucket is None or found_idx is None:
            raise ValueError(
                f"Item '{item or clean_item_id}' not found in player persona inventory."
            )
        base_item = found_bucket[found_idx]
        updated_label = base_item.name
        if new_name is not UNSET and new_name is not None:
            cleaned_new = strip_item_location_affixes(str(new_name))[:160]
            if not cleaned_new:
                raise ValueError("Item name cannot be empty.")
            updated_label = cleaned_new
        next_note, next_flags, next_lore = cls._persona_item_resolve_metadata_conn(
            conn,
            campaign_id=campaign_id,
            world_id=world_id,
            valid_turn_ids=valid_turn_ids,
            base_item=base_item,
            note=note,
            flags=flags,
            lore_id=lore_id,
        )
        next_secret = (
            base_item.is_secret
            if (is_secret is UNSET or is_secret is None)
            else bool(is_secret)
        )
        if trigger_keywords is UNSET:
            old_defaults = {
                base_item.name.strip().lower(),
                normalize_persona_item_key(base_item.name),
            }
            cur_kws = [k.strip().lower() for k in base_item.trigger_keywords if k.strip()]
            if updated_label != base_item.name and (
                not cur_kws or (len(cur_kws) == 1 and cur_kws[0] in old_defaults)
            ):
                next_kws = [updated_label.lower()]
            else:
                next_kws = cur_kws
        else:
            next_kws = cls._persona_item_normalize_keywords(
                trigger_keywords, fallback_name=updated_label
            )
        next_links = (
            list(base_item.unlocks_links)
            if unlocks_links is UNSET
            else list(unlocks_links)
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
                "is_secret": next_secret,
                "trigger_keywords": next_kws,
            }
        )
        found_bucket[found_idx] = updated_item
        return base_item, updated_item

    @staticmethod
    def _persona_item_backfill_parent_conn(
        conn: sqlite3.Connection,
        *,
        parent_turn_id: str | None,
        parent_backfill_target: tuple[PersonaItemInstance, PersonaItemInstance] | None,
    ) -> None:
        if parent_backfill_target is None or not parent_turn_id:
            return
        orig_it, upd_it = parent_backfill_target
        if not (
            upd_it.note
            or upd_it.directives
            or upd_it.flags
            or upd_it.lore_id
            or upd_it.unlocks_links
            or upd_it.trigger_keywords != orig_it.trigger_keywords
        ):
            return
        p_row = conn.execute(
            "SELECT equipped_json, inventory_json FROM persona_turn_states WHERE turn_id = ?",
            (parent_turn_id,),
        ).fetchone()
        if not p_row:
            return
        p_eq = [
            PersonaItemInstance.model_validate(it)
            for it in json.loads(p_row["equipped_json"] or "[]")
        ]
        p_inv = [
            PersonaItemInstance.model_validate(it)
            for it in json.loads(p_row["inventory_json"] or "[]")
        ]
        orig_key = normalize_item_key(orig_it.name)
        parent_changed = False
        for p_bucket in (p_eq, p_inv):
            for i, p_it in enumerate(p_bucket):
                if p_it.id == orig_it.id or normalize_item_key(p_it.name) == orig_key:
                    if not p_it.note and not p_it.directives and not p_it.flags and p_it.lore_id is None and not p_it.unlocks_links:
                        p_defaults = {
                            p_it.name.strip().lower(),
                            normalize_persona_item_key(p_it.name),
                        }
                        p_kws = [k.strip().lower() for k in p_it.trigger_keywords if k.strip()]
                        next_p_kws = (
                            list(upd_it.trigger_keywords)
                            if not p_kws or (len(p_kws) == 1 and p_kws[0] in p_defaults)
                            else p_kws
                        )
                        p_bucket[i] = p_it.model_copy(
                            update={
                                "id": upd_it.id,
                                "note": upd_it.note,
                                "directives": upd_it.directives,
                                "flags": list(upd_it.flags),
                                "lore_id": upd_it.lore_id,
                                "unlocks_links": [ov.model_copy() for ov in upd_it.unlocks_links],
                                "trigger_keywords": next_p_kws,
                            }
                        )
                        parent_changed = True
                    break
            if parent_changed:
                break
        if parent_changed:
            conn.execute(
                """
                UPDATE persona_turn_states
                SET equipped_json = ?, inventory_json = ?
                WHERE turn_id = ?
                """,
                (
                    json.dumps([it.model_dump() for it in p_eq]),
                    json.dumps([it.model_dump() for it in p_inv]),
                    parent_turn_id,
                ),
            )

    @staticmethod
    def _persona_item_seed_from_snapshot(
        persona_snapshot: PersonaRecord | None,
    ) -> tuple[list[PersonaItemInstance], list[PersonaItemInstance], str, str]:
        eq = [PersonaItemInstance.model_validate(it) for it in (persona_snapshot.equipped if persona_snapshot else [])]
        inv = [PersonaItemInstance.model_validate(it) for it in (persona_snapshot.inventory if persona_snapshot else [])]
        return eq, inv, "unspecified", ""

    @staticmethod
    def _mirror_persona_char_state_items_conn(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        persona_character_id: str | None,
        equipped: list[PersonaItemInstance],
        inventory: list[PersonaItemInstance],
    ) -> None:
        if not persona_character_id:
            return
        conn.execute(
            """
            UPDATE character_states
            SET equipped_json = ?, inventory_json = ?
            WHERE turn_id = ? AND character_id = ?
            """,
            (
                json.dumps([it.model_dump() for it in equipped]),
                json.dumps([it.model_dump() for it in inventory]),
                turn_id,
                persona_character_id,
            ),
        )

    def mutate_campaign_persona_item(
        self,
        campaign_id: str,
        *,
        item: str = "",
        item_id: str | None = None,
        action: str,
        target: str | None = None,
        new_name: str | None | Any = UNSET,
        note: str | None | Any = UNSET,
        directives: str | None | Any = UNSET,
        flags: list[ItemFlag] | None | Any = UNSET,
        lore_id: str | None | Any = UNSET,
        unlocks_links: list[MovementLinkOverride] | None | Any = UNSET,
        is_secret: bool | None | Any = UNSET,
        trigger_keywords: list[str] | None | Any = UNSET,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Equip, unequip, remove, add, or update a player persona item on the active leaf turn."""
        if action not in ("equip", "unequip", "remove", "add", "update"):
            raise ValueError(
                f"Invalid persona item action '{action}'. Must be 'equip', 'unequip', 'remove', 'add', or 'update'."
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
                "SELECT active_leaf_turn_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            leaf_turn_id = (
                camp_row["active_leaf_turn_id"]
                if camp_row and camp_row["active_leaf_turn_id"]
                else campaign.active_leaf_turn_id
            )
            turn_row = conn.execute(
                "SELECT id, parent_turn_id FROM turn_nodes WHERE id = ? AND campaign_id = ?",
                (leaf_turn_id, campaign_id),
            ).fetchone()
            if not turn_row:
                raise KeyError(f"Turn '{leaf_turn_id}' not found")

            valid_turn_ids = walk_campaign_branch_turn_ids_conn(
                conn, campaign_id=campaign_id, leaf_turn_id=leaf_turn_id
            )
            pts_row = conn.execute(
                """
                SELECT equipped_json, inventory_json, physical_stance, physical_context,
                       player_bypass_blocked_links_json
                FROM persona_turn_states
                WHERE turn_id = ?
                """,
                (leaf_turn_id,),
            ).fetchone()
            if pts_row:
                equipped = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(pts_row["equipped_json"] or "[]")
                ]
                inventory = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(pts_row["inventory_json"] or "[]")
                ]
                stance = normalize_physical_stance(pts_row["physical_stance"])
                pctx = sanitize_physical_context(pts_row["physical_context"])
                pb_raw = (
                    pts_row["player_bypass_blocked_links_json"]
                    if "player_bypass_blocked_links_json" in pts_row.keys()
                    and pts_row["player_bypass_blocked_links_json"]
                    else "[]"
                )
            else:
                equipped, inventory, stance, pctx = self._persona_item_seed_from_snapshot(
                    campaign.persona_snapshot
                )
                pb_raw = "[]"

            equipped, inventory, parent_backfill_target = self._persona_item_apply_action_conn(
                conn,
                campaign_id=campaign_id, world_id=campaign.world_id, leaf_turn_id=leaf_turn_id,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                valid_turn_ids=valid_turn_ids, equipped=equipped, inventory=inventory,
                action=action, target=target, item=item, clean_item_id=clean_item_id,
                clean_target=clean_target, raw_item_low=raw_item_low, target_key=target_key,
                new_name=new_name, note=note, directives=directives, flags=flags,
                lore_id=lore_id, unlocks_links=unlocks_links,
                is_secret=is_secret, trigger_keywords=trigger_keywords,
            )
            conn.execute(
                """
                INSERT INTO persona_turn_states (
                    turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                    player_bypass_blocked_links_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    equipped_json = excluded.equipped_json,
                    inventory_json = excluded.inventory_json
                """,
                (
                    leaf_turn_id,
                    json.dumps([it.model_dump() for it in equipped]),
                    json.dumps([it.model_dump() for it in inventory]),
                    stance,
                    pctx,
                    pb_raw,
                ),
            )
            self._mirror_persona_char_state_items_conn(
                conn,
                turn_id=leaf_turn_id,
                persona_character_id=campaign.persona_character_id,
                equipped=equipped,
                inventory=inventory,
            )
            self._persona_item_backfill_parent_conn(
                conn,
                parent_turn_id=turn_row["parent_turn_id"],
                parent_backfill_target=parent_backfill_target,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
