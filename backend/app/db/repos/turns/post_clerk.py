"""Phase 5 post-clerk turn snapshot and character-state commit mixin."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import sqlite3
from typing import Any

from app.db.repos.appointment_history import AppointmentHistoryMixin

from app.db.repos.base import (
    _dump_arc_objective_json,
    _dump_care_state_json,
    _dump_join_meta_json,
    _dump_movement_plan_json,
    _dump_provenance_json,
    _merge_live_clerk_state_items,
    _parse_care_state_json,
    _parse_join_meta_json,
)
from app.db.repos.fog_of_war import sync_post_clerk_pov_discoveries_conn
from app.db.repos.turns.props_and_hydration import _merge_spawned_props
from app.schemas.character import (
    CharacterStateSnapshot,
    ItemInstance,
    coerce_item_list,
    dump_items_json,
    normalize_item_key,
)
from app.schemas.persona import PersonaItemInstance, PersonaTurnStateSnapshot
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.spatial_links import (
    _dedupe_schema_link_overrides,
    coerce_edge_block_overrides,
)
from app.schemas.turn import (
    PlayerInventoryDelta,
    PostTurnStateDelta,
    SpawnedLocationProp,
    TurnNodeRecord,
    WorldStateSnapshot,
)


class TurnsPostClerkMixin:
    """Commit Phase 4/5 post-turn clerk deltas atomically."""

    @staticmethod
    def _parse_existing_json_list(existing_ws: sqlite3.Row | None, col: str) -> list[Any]:
        if not existing_ws or col not in existing_ws.keys() or not existing_ws[col]:
            return []
        try:
            return list(json.loads(existing_ws[col] or "[]"))
        except Exception:
            return []

    @classmethod
    def _merge_and_update_post_clerk_world_snapshot_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        updated_world_snapshot: WorldStateSnapshot,
    ) -> None:
        """Merge existing snapshot discovery/prop/depth sets and update world_state_snapshots."""
        existing_ws = conn.execute(
            """
            SELECT visited_location_ids_json, visited_container_ids_json,
                   revealed_lore_ids_json, revealed_edge_ids_json,
                   revealed_prop_ids_json, claimed_prop_ids_json,
                   spawned_props_json, location_search_last_turn_depth_json,
                   auto_spawned_prop_location_ids_json, met_character_ids_json
            FROM world_state_snapshots WHERE turn_id = ?
            """,
            (turn_id,),
        ).fetchone()
        ex_keys = existing_ws.keys() if existing_ws else ()

        existing_spawned: list[SpawnedLocationProp] = []
        if existing_ws and "spawned_props_json" in ex_keys and existing_ws["spawned_props_json"]:
            try:
                existing_spawned = [
                    SpawnedLocationProp.model_validate(sp)
                    for sp in json.loads(existing_ws["spawned_props_json"] or "[]")
                ]
            except Exception:
                existing_spawned = []

        existing_search_depths: dict[str, int] = {}
        if (
            existing_ws
            and "location_search_last_turn_depth_json" in ex_keys
            and existing_ws["location_search_last_turn_depth_json"]
        ):
            try:
                raw_sd = json.loads(existing_ws["location_search_last_turn_depth_json"] or "{}")
                if isinstance(raw_sd, dict):
                    existing_search_depths = {str(k): int(v) for k, v in raw_sd.items()}
            except Exception:
                existing_search_depths = {}

        def _union_list(col: str, vals: list[str] | None) -> list[str]:
            return list(dict.fromkeys([*cls._parse_existing_json_list(existing_ws, col), *(vals or [])]))

        merged_visited = _union_list(
            "visited_location_ids_json",
            [*(updated_world_snapshot.visited_location_ids or []), *([updated_world_snapshot.active_location_id] if updated_world_snapshot.active_location_id else [])],
        )
        merged_visited_containers = _union_list("visited_container_ids_json", updated_world_snapshot.visited_container_ids)
        merged_revealed_lore = _union_list("revealed_lore_ids_json", updated_world_snapshot.revealed_lore_ids)
        merged_revealed_edges = _union_list("revealed_edge_ids_json", updated_world_snapshot.revealed_edge_ids)
        merged_revealed_props = _union_list("revealed_prop_ids_json", updated_world_snapshot.revealed_prop_ids)
        merged_claimed_props = _union_list("claimed_prop_ids_json", updated_world_snapshot.claimed_prop_ids)
        merged_spawned_props = _merge_spawned_props(
            existing_spawned, list(updated_world_snapshot.spawned_props or [])
        )
        merged_search_depths = {
            **existing_search_depths,
            **(updated_world_snapshot.location_search_last_turn_depth or {}),
        }
        merged_auto_spawned_locs = _union_list("auto_spawned_prop_location_ids_json", updated_world_snapshot.auto_spawned_prop_location_ids)
        merged_met_char_ids = _union_list("met_character_ids_json", updated_world_snapshot.met_character_ids)

        conn.execute(
            """
            UPDATE world_state_snapshots
            SET world_timestamp = ?, active_location_id = ?, scene_flags_json = ?,
                campaign_elapsed_minutes = ?, visited_location_ids_json = ?,
                visited_container_ids_json = ?, revealed_lore_ids_json = ?,
                revealed_edge_ids_json = ?, edge_block_overrides_json = ?,
                revealed_prop_ids_json = ?,
                claimed_prop_ids_json = ?, spawned_props_json = ?,
                location_search_last_turn_depth_json = ?,
                auto_spawned_prop_location_ids_json = ?, parties_json = ?,
                met_character_ids_json = ?
            WHERE turn_id = ?
            """,
            (
                updated_world_snapshot.world_timestamp,
                updated_world_snapshot.active_location_id,
                json.dumps(updated_world_snapshot.scene_flags),
                int(updated_world_snapshot.campaign_elapsed_minutes),
                json.dumps(merged_visited),
                json.dumps(merged_visited_containers),
                json.dumps(merged_revealed_lore),
                json.dumps(merged_revealed_edges),
                json.dumps(
                    coerce_edge_block_overrides(
                        getattr(updated_world_snapshot, "edge_block_overrides", None) or {}
                    )
                ),
                json.dumps(merged_revealed_props),
                json.dumps(merged_claimed_props),
                json.dumps([sp.model_dump() for sp in merged_spawned_props]),
                json.dumps(merged_search_depths),
                json.dumps(merged_auto_spawned_locs),
                json.dumps([p.model_dump() for p in updated_world_snapshot.parties]),
                json.dumps(merged_met_char_ids),
                turn_id,
            ),
        )

    @staticmethod
    def _merge_live_clerk_persona_items(
        clerk_equipped: list[PersonaItemInstance],
        clerk_inventory: list[PersonaItemInstance],
        live_equipped: list[PersonaItemInstance],
        live_inventory: list[PersonaItemInstance],
        *,
        claimed_player_items: list[PersonaItemInstance] | None,
        removed_player_item_ids: set[str] | None = None,
    ) -> tuple[list[PersonaItemInstance], list[PersonaItemInstance]]:
        """Preserve authoritative live persona inventory edits while applying Phase 5 claims/transfers."""
        clerk_by_id: dict[str, PersonaItemInstance] = {}
        clerk_by_key: dict[str, PersonaItemInstance] = {}
        for ci in [*clerk_equipped, *clerk_inventory]:
            clerk_by_id[ci.id] = ci
            ck = normalize_item_key(ci.name)
            if ck and ck not in clerk_by_key:
                clerk_by_key[ck] = ci

        if claimed_player_items is not None or removed_player_item_ids is not None:
            rem_ids = removed_player_item_ids or set()

            def _with_clerk_links(it: PersonaItemInstance) -> PersonaItemInstance:
                cm = clerk_by_id.get(it.id) or clerk_by_key.get(normalize_item_key(it.name))
                if cm is None or not cm.unlocks_links:
                    return it
                merged_links = _dedupe_schema_link_overrides(
                    [*it.unlocks_links, *cm.unlocks_links]
                )[:32]
                return it.model_copy(update={"unlocks_links": merged_links})

            merged_eq = [
                _with_clerk_links(it)
                for it in live_equipped
                if "permanent" in it.flags or it.id not in rem_ids
            ]
            merged_inv = [
                _with_clerk_links(it)
                for it in live_inventory
                if "permanent" in it.flags or it.id not in rem_ids
            ]
            present_ids = {it.id for it in [*merged_eq, *merged_inv]}
            present_keys = {normalize_item_key(it.name) for it in [*merged_eq, *merged_inv]}
            for claimed in (claimed_player_items or ()):
                ck = normalize_item_key(claimed.name)
                if claimed.id not in present_ids and ck not in present_keys:
                    merged_inv.append(_with_clerk_links(claimed))
                    present_ids.add(claimed.id)
                    present_keys.add(ck)
            return merged_eq, merged_inv

        live_by_id: dict[str, PersonaItemInstance] = {}
        live_by_key: dict[str, PersonaItemInstance] = {}
        for li in [*live_equipped, *live_inventory]:
            live_by_id[li.id] = li
            k = normalize_item_key(li.name)
            if k and k not in live_by_key:
                live_by_key[k] = li

        def _overlay(items: list[PersonaItemInstance]) -> list[PersonaItemInstance]:
            out: list[PersonaItemInstance] = []
            for it in items:
                live = live_by_id.get(it.id) or live_by_key.get(normalize_item_key(it.name))
                if live is not None:
                    merged_links = _dedupe_schema_link_overrides(
                        [*live.unlocks_links, *it.unlocks_links]
                    )[:32]
                    it = it.model_copy(
                        update={
                            "id": live.id,
                            "note": live.note,
                            "directives": live.directives,
                            "flags": list(live.flags),
                            "lore_id": live.lore_id,
                            "is_secret": live.is_secret,
                            "trigger_keywords": list(live.trigger_keywords),
                            "unlocks_links": merged_links,
                        }
                    )
                out.append(it)
            return out

        return _overlay(clerk_equipped), _overlay(clerk_inventory)

    @staticmethod
    def _apply_live_player_item_delta(
        clerk_equipped: Sequence[PersonaItemInstance | ItemInstance],
        clerk_inventory: Sequence[PersonaItemInstance | ItemInstance],
        live_equipped: Sequence[PersonaItemInstance | ItemInstance],
        live_inventory: Sequence[PersonaItemInstance | ItemInstance],
        *,
        delta: PlayerInventoryDelta,
    ) -> tuple[list[PersonaItemInstance], list[PersonaItemInstance]]:
        """Apply exact turn item deltas onto live POV items while preserving manual edits and link bindings."""
        def _to_persona_inst(raw_item: PersonaItemInstance | ItemInstance) -> PersonaItemInstance:
            if isinstance(raw_item, PersonaItemInstance):
                return raw_item
            return PersonaItemInstance.model_validate(raw_item.model_dump())

        clerk_by_id: dict[str, PersonaItemInstance] = {}
        clerk_by_key: dict[str, PersonaItemInstance] = {}
        for raw_ci in [*clerk_equipped, *clerk_inventory]:
            ci = _to_persona_inst(raw_ci)
            clerk_by_id[ci.id] = ci
            ck = normalize_item_key(ci.name)
            if ck and ck not in clerk_by_key:
                clerk_by_key[ck] = ci

        def _with_clerk_links(it: PersonaItemInstance) -> PersonaItemInstance:
            cm = clerk_by_id.get(it.id) or clerk_by_key.get(normalize_item_key(it.name))
            if cm is None or not cm.unlocks_links:
                return it
            merged_links = _dedupe_schema_link_overrides(
                [*it.unlocks_links, *cm.unlocks_links]
            )[:32]
            return it.model_copy(update={"unlocks_links": merged_links})

        rem_ids = set(delta.removed_item_ids or ())
        merged_eq = [
            _with_clerk_links(_to_persona_inst(it))
            for it in live_equipped
            if "permanent" in it.flags or it.id not in rem_ids
        ]
        merged_inv = [
            _with_clerk_links(_to_persona_inst(it))
            for it in live_inventory
            if "permanent" in it.flags or it.id not in rem_ids
        ]
        present_ids = {it.id for it in [*merged_eq, *merged_inv]}
        present_keys = {normalize_item_key(it.name) for it in [*merged_eq, *merged_inv]}

        for added in delta.added_items:
            ak = normalize_item_key(added.name)
            if added.id not in present_ids and ak not in present_keys:
                merged_inv.append(_with_clerk_links(added))
                present_ids.add(added.id)
                present_keys.add(ak)
        for acq_eq in delta.acquired_equipped_items:
            ak = normalize_item_key(acq_eq.name)
            if acq_eq.id not in present_ids and ak not in present_keys:
                merged_eq.append(_with_clerk_links(acq_eq))
                present_ids.add(acq_eq.id)
                present_keys.add(ak)

        equip_ids = set(delta.equipped_item_ids or ())
        unequip_ids = set(delta.unequipped_item_ids or ())
        if not equip_ids and not unequip_ids:
            return merged_eq, merged_inv

        final_eq: list[PersonaItemInstance] = []
        final_inv: list[PersonaItemInstance] = []
        for it in merged_eq:
            if it.id in unequip_ids and it.id not in equip_ids:
                final_inv.append(it)
            else:
                final_eq.append(it)
        for it in merged_inv:
            if it.id in equip_ids:
                final_eq.append(it)
            else:
                final_inv.append(it)
        return final_eq, final_inv

    @staticmethod
    def _sync_post_clerk_pov_location_and_persona_conn(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        persona_char_id: str | None,
        turn_pov_id: str | None,
        clerk_by_cid: Mapping[str, CharacterStateSnapshot],
        updated_persona_turn_state: PersonaTurnStateSnapshot | None,
        merged_p_eq: list[PersonaItemInstance],
        merged_p_inv: list[PersonaItemInstance],
    ) -> None:
        if turn_pov_id and turn_pov_id in clerk_by_cid:
            pov_loc = clerk_by_cid[turn_pov_id].current_location_id
            if pov_loc:
                conn.execute(
                    "UPDATE world_state_snapshots SET active_location_id = ? WHERE turn_id = ?",
                    (pov_loc, turn_id),
                )
        if updated_persona_turn_state is None:
            return
        mirror_target_id: str | None = None
        if turn_pov_id:
            if turn_pov_id not in clerk_by_cid:
                mirror_target_id = turn_pov_id
        elif persona_char_id and persona_char_id not in clerk_by_cid:
            mirror_target_id = persona_char_id
        if mirror_target_id:
            conn.execute(
                """
                UPDATE character_states
                SET equipped_json = ?,
                    inventory_json = ?,
                    physical_stance = ?,
                    physical_context = ?,
                    bypass_blocked_links_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (
                    json.dumps([it.model_dump() for it in merged_p_eq]),
                    json.dumps([it.model_dump() for it in merged_p_inv]),
                    normalize_physical_stance(updated_persona_turn_state.physical_stance),
                    sanitize_physical_context(updated_persona_turn_state.physical_context),
                    json.dumps(
                        [
                            ov.model_dump()
                            for ov in (updated_persona_turn_state.player_bypass_blocked_links or [])
                        ]
                    ),
                    turn_id,
                    mirror_target_id,
                ),
            )

    @classmethod
    def _upsert_single_post_clerk_character_state_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        st: CharacterStateSnapshot,
        is_active_pov: bool = False,
        player_inventory_delta: PlayerInventoryDelta | None = None,
        clerk_player_state: PersonaTurnStateSnapshot | None = None,
    ) -> None:
        live_row = conn.execute(
            "SELECT equipped_json, inventory_json, affective_state_json, join_meta_json FROM character_states WHERE turn_id = ? AND character_id = ?",
            (turn_id, st.character_id),
        ).fetchone()
        eff_care = st.care_state
        eff_join_meta = st.join_meta
        if live_row:
            live_eq = coerce_item_list(json.loads(live_row["equipped_json"] or "[]"), default_is_secret=False)
            live_inv = coerce_item_list(json.loads(live_row["inventory_json"] or "[]"), default_is_secret=True)
            if is_active_pov and player_inventory_delta is not None:
                ref_eq = clerk_player_state.equipped if clerk_player_state is not None else st.equipped
                ref_inv = clerk_player_state.inventory if clerk_player_state is not None else st.inventory
                p_eq, p_inv = cls._apply_live_player_item_delta(
                    ref_eq,
                    ref_inv,
                    live_eq,
                    live_inv,
                    delta=player_inventory_delta,
                )
                merged_eq = [ItemInstance.model_validate(it.model_dump()) for it in p_eq]
                merged_inv = [ItemInstance.model_validate(it.model_dump()) for it in p_inv]
            else:
                merged_eq, merged_inv = _merge_live_clerk_state_items(
                    st.equipped, st.inventory, live_eq, live_inv
                )
            if eff_care is None and "affective_state_json" in live_row.keys():
                eff_care = _parse_care_state_json(live_row["affective_state_json"])
            if eff_join_meta is None and "join_meta_json" in live_row.keys():
                eff_join_meta = _parse_join_meta_json(live_row["join_meta_json"])
        else:
            merged_eq, merged_inv = list(st.equipped), list(st.inventory)
        if eff_join_meta is not None and eff_join_meta.arrival_cue_pending:
            eff_join_meta = eff_join_meta.without_pending_arrival_cue()

        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan,
                relationship_notes_json, equipped_json, inventory_json,
                unlocked_persona_keys_json, persona_knowledge_provenance_json,
                affective_state_json, physical_stance, physical_context,
                arc_objective_json, movement_plan_json, join_meta_json,
                bypass_blocked_links_json, discovered_state_json,
                actor_disclosures_json, actor_disclosure_provenance_json,
                autonomy_stance, handover_seeded_at_turn_id, paused_transit_from_location_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(turn_id, character_id) DO UPDATE SET
                current_location_id = excluded.current_location_id,
                mood_label = excluded.mood_label,
                valence = excluded.valence,
                arousal = excluded.arousal,
                active_want = excluded.active_want,
                active_plan = excluded.active_plan,
                relationship_notes_json = excluded.relationship_notes_json,
                equipped_json = excluded.equipped_json,
                inventory_json = excluded.inventory_json,
                unlocked_persona_keys_json = excluded.unlocked_persona_keys_json,
                persona_knowledge_provenance_json = excluded.persona_knowledge_provenance_json,
                affective_state_json = excluded.affective_state_json,
                physical_stance = excluded.physical_stance,
                physical_context = excluded.physical_context,
                arc_objective_json = excluded.arc_objective_json,
                movement_plan_json = excluded.movement_plan_json,
                join_meta_json = excluded.join_meta_json,
                bypass_blocked_links_json = excluded.bypass_blocked_links_json,
                discovered_state_json = excluded.discovered_state_json,
                actor_disclosures_json = excluded.actor_disclosures_json,
                actor_disclosure_provenance_json = excluded.actor_disclosure_provenance_json,
                autonomy_stance = excluded.autonomy_stance,
                handover_seeded_at_turn_id = excluded.handover_seeded_at_turn_id,
                paused_transit_from_location_id = excluded.paused_transit_from_location_id
            """,
            (
                turn_id,
                st.character_id,
                st.current_location_id,
                st.mood_label,
                st.valence,
                st.arousal,
                st.active_want,
                st.active_plan,
                json.dumps(st.relationship_notes),
                dump_items_json(merged_eq),
                dump_items_json(merged_inv),
                json.dumps(st.unlocked_persona_keys),
                _dump_provenance_json(st.persona_knowledge_provenance),
                _dump_care_state_json(eff_care),
                normalize_physical_stance(st.physical_stance),
                sanitize_physical_context(st.physical_context),
                _dump_arc_objective_json(st.arc_objective),
                _dump_movement_plan_json(st.movement_plan),
                _dump_join_meta_json(eff_join_meta),
                json.dumps([ov.model_dump() for ov in st.bypass_blocked_links]),
                st.discovered_state.model_dump_json(),
                json.dumps(st.actor_disclosures),
                _dump_provenance_json(st.actor_disclosure_provenance),
                st.autonomy_stance,
                st.handover_seeded_at_turn_id,
                st.paused_transit_from_location_id,
            ),
        )

    @classmethod
    def _upsert_post_clerk_persona_and_characters_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        updated_character_state: CharacterStateSnapshot | None,
        extra_character_states: list[CharacterStateSnapshot] | None,
        updated_persona_turn_state: PersonaTurnStateSnapshot | None,
        claimed_player_items: list[PersonaItemInstance] | None = None,
        removed_player_item_ids: set[str] | None = None,
        player_inventory_delta: PlayerInventoryDelta | None = None,
    ) -> tuple[str | None, dict[str, CharacterStateSnapshot]]:
        """Upsert updated persona_turn_states and live-merged character_states rows."""
        camp_row = conn.execute(
            """
            SELECT c.persona_character_id, c.active_pov_actor_id, tn.pov_actor_id
            FROM turn_nodes tn
            JOIN campaigns c ON c.id = tn.campaign_id
            WHERE tn.id = ?
            """,
            (turn_id,),
        ).fetchone()
        camp_keys = camp_row.keys() if camp_row else ()
        persona_char_id = (
            str(camp_row["persona_character_id"]).strip() or None
            if camp_row and "persona_character_id" in camp_keys and camp_row["persona_character_id"]
            else None
        )
        turn_pov_id = (
            (str(camp_row["pov_actor_id"]).strip() or None if camp_row and "pov_actor_id" in camp_keys and camp_row["pov_actor_id"] else None)
            or (str(camp_row["active_pov_actor_id"]).strip() or None if camp_row and "active_pov_actor_id" in camp_keys and camp_row["active_pov_actor_id"] else None)
            or persona_char_id
        )
        is_persona_pov = not turn_pov_id or turn_pov_id == persona_char_id

        eff_delta = player_inventory_delta
        if eff_delta is None and (claimed_player_items is not None or removed_player_item_ids is not None):
            eff_delta = PlayerInventoryDelta(
                added_items=list(claimed_player_items or ()),
                removed_item_ids=set(removed_player_item_ids or ()),
            )

        merged_p_eq: list[PersonaItemInstance] = []
        merged_p_inv: list[PersonaItemInstance] = []
        if updated_persona_turn_state is not None:
            if is_persona_pov:
                live_row = conn.execute(
                    "SELECT equipped_json, inventory_json FROM persona_turn_states WHERE turn_id = ?",
                    (turn_id,),
                ).fetchone()
            else:
                live_row = conn.execute(
                    "SELECT equipped_json, inventory_json FROM character_states WHERE turn_id = ? AND character_id = ?",
                    (turn_id, turn_pov_id),
                ).fetchone()
            if live_row and eff_delta is not None:
                live_eq = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(live_row["equipped_json"] or "[]")
                ]
                live_inv = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(live_row["inventory_json"] or "[]")
                ]
                merged_p_eq, merged_p_inv = cls._apply_live_player_item_delta(
                    list(updated_persona_turn_state.equipped),
                    list(updated_persona_turn_state.inventory),
                    live_eq,
                    live_inv,
                    delta=eff_delta,
                )
            elif live_row:
                live_eq = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(live_row["equipped_json"] or "[]")
                ]
                live_inv = [
                    PersonaItemInstance.model_validate(it)
                    for it in json.loads(live_row["inventory_json"] or "[]")
                ]
                merged_p_eq, merged_p_inv = cls._merge_live_clerk_persona_items(
                    list(updated_persona_turn_state.equipped),
                    list(updated_persona_turn_state.inventory),
                    live_eq,
                    live_inv,
                    claimed_player_items=claimed_player_items,
                    removed_player_item_ids=removed_player_item_ids,
                )
            else:
                merged_p_eq = list(updated_persona_turn_state.equipped)
                merged_p_inv = list(updated_persona_turn_state.inventory)
            if is_persona_pov:
                conn.execute(
                    """
                    INSERT INTO persona_turn_states (
                        turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                        player_bypass_blocked_links_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(turn_id) DO UPDATE SET
                        equipped_json = excluded.equipped_json,
                        inventory_json = excluded.inventory_json,
                        physical_stance = excluded.physical_stance,
                        physical_context = excluded.physical_context,
                        player_bypass_blocked_links_json = excluded.player_bypass_blocked_links_json
                    """,
                    (
                        turn_id,
                        json.dumps([it.model_dump() for it in merged_p_eq]),
                        json.dumps([it.model_dump() for it in merged_p_inv]),
                        normalize_physical_stance(updated_persona_turn_state.physical_stance),
                        sanitize_physical_context(updated_persona_turn_state.physical_context),
                        json.dumps(
                            [
                                ov.model_dump()
                                for ov in (updated_persona_turn_state.player_bypass_blocked_links or [])
                            ]
                        ),
                    ),
                )

        clerk_states = (
            [updated_character_state] if updated_character_state is not None else []
        ) + list(extra_character_states or [])
        clerk_by_cid = {st.character_id: st for st in clerk_states}
        cls._sync_post_clerk_pov_location_and_persona_conn(
            conn,
            turn_id=turn_id,
            persona_char_id=persona_char_id,
            turn_pov_id=turn_pov_id,
            clerk_by_cid=clerk_by_cid,
            updated_persona_turn_state=updated_persona_turn_state,
            merged_p_eq=merged_p_eq,
            merged_p_inv=merged_p_inv,
        )
        for st in clerk_states:
            cls._upsert_single_post_clerk_character_state_conn(
                conn,
                turn_id=turn_id,
                st=st,
                is_active_pov=(turn_pov_id is not None and st.character_id == turn_pov_id),
                player_inventory_delta=eff_delta,
                clerk_player_state=updated_persona_turn_state,
            )
        return turn_pov_id, clerk_by_cid

    def update_turn_post_clerk(
        self,
        *,
        turn_id: str,
        post_turn: PostTurnStateDelta,
        updated_world_snapshot: WorldStateSnapshot,
        updated_character_state: CharacterStateSnapshot | None,
        extra_character_states: list[CharacterStateSnapshot] | None = None,
        updated_persona_turn_state: PersonaTurnStateSnapshot | None = None,
        claimed_player_items: list[PersonaItemInstance] | None = None,
        removed_player_item_ids: set[str] | None = None,
        player_inventory_delta: PlayerInventoryDelta | None = None,
        appointment_history_rows: Sequence[Mapping[str, Any]] | None = None,
    ) -> TurnNodeRecord:
        """Commit Phase 4 Post-Turn Clerk mutations (clock advance, spatial move, affect notes)."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            parent_row = conn.execute(
                "SELECT campaign_id FROM turn_nodes WHERE id = ?", (turn_id,)
            ).fetchone()
            if not parent_row:
                conn.rollback()
                raise KeyError(
                    f"Turn node '{turn_id}' was deleted before Phase 5 Clerk commit"
                )
            conn.execute(
                "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
                (post_turn.model_dump_json(), turn_id),
            )
            self._merge_and_update_post_clerk_world_snapshot_conn(
                conn, turn_id=turn_id, updated_world_snapshot=updated_world_snapshot
            )
            eff_pov_id, clerk_by_cid = self._upsert_post_clerk_persona_and_characters_conn(
                conn,
                turn_id=turn_id,
                updated_character_state=updated_character_state,
                extra_character_states=extra_character_states,
                updated_persona_turn_state=updated_persona_turn_state,
                claimed_player_items=claimed_player_items,
                removed_player_item_ids=removed_player_item_ids,
                player_inventory_delta=player_inventory_delta,
            )
            sync_post_clerk_pov_discoveries_conn(
                conn,
                turn_id=turn_id,
                pov_actor_id=eff_pov_id,
                clerk_by_cid=clerk_by_cid,
                updated_world_snapshot=updated_world_snapshot,
            )
            if appointment_history_rows:
                AppointmentHistoryMixin.upsert_appointment_history_rows_conn(
                    conn,
                    campaign_id=str(parent_row["campaign_id"]),
                    turn_id=turn_id,
                    rows=appointment_history_rows,
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_turn_node(turn_id)
