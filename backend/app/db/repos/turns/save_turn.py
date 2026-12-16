"""Turn node and initial snapshot persistence mixin."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from app.db.repos.appointment_history import AppointmentHistoryMixin
from app.db.repos.base import (
    _dump_arc_objective_json,
    _dump_care_state_json,
    _dump_join_meta_json,
    _dump_movement_plan_json,
    _dump_provenance_json,
    utc_now_iso,
)
from app.db.repos.campaign_bundled_helpers import (
    is_character_retired_on_branch,
    load_active_branch_turn_ids_conn,
)
from app.db.repos.fog_of_war import merge_discovered_states
from app.db.repos.turns.props_and_hydration import (
    _merge_spawned_props,
    _row_to_character_snapshot,
)
from app.schemas.actor_identity import resolve_turn_pov_actor_id
from app.schemas.character import (
    CharacterDiscoveredState,
    CharacterStateSnapshot,
    CognitionBlock,
    dump_items_json,
)
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.spatial_links import coerce_edge_block_overrides
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.routing import TurnRoutingDecision
from app.schemas.telemetry import TurnTelemetry
from app.schemas.turn import (
    CharacterWhisper,
    NON_CHARACTER_ACTORS,
    PostTurnStateDelta,
    PreTurnAnalysis,
    RecalledMemoryItem,
    SpawnedLocationProp,
    TurnNodeRecord,
    WorldStateSnapshot,
)


class TurnsSaveMixin:
    """Persist new turn nodes, world snapshots, and inherited character/persona states."""

    @staticmethod
    def _merge_unique_str_list(
        current: list[str] | None,
        parent_raw_json: str | None,
        *,
        always_union: bool = False,
    ) -> list[str]:
        base = list(dict.fromkeys(current or []))
        if (current and not always_union) or not parent_raw_json:
            return base
        try:
            parent_vals = json.loads(parent_raw_json or "[]")
        except Exception:
            parent_vals = []
        return list(dict.fromkeys([*parent_vals, *base]))

    @classmethod
    def _build_turn_world_snapshot_row_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        parent_turn_id: str | None,
        world_snapshot: WorldStateSnapshot,
    ) -> None:
        """Inherit missing parent world-snapshot tracking sets and insert world_state_snapshots."""
        visited_ids = list(
            dict.fromkeys(
                [
                    *(world_snapshot.visited_location_ids or []),
                    *([world_snapshot.active_location_id] if world_snapshot.active_location_id else []),
                ]
            )
        )
        visited_container_ids = list(dict.fromkeys(world_snapshot.visited_container_ids or []))
        revealed_lore_ids = list(dict.fromkeys(world_snapshot.revealed_lore_ids or []))
        revealed_edge_ids = list(dict.fromkeys(world_snapshot.revealed_edge_ids or []))
        revealed_prop_ids = list(dict.fromkeys(world_snapshot.revealed_prop_ids or []))
        claimed_prop_ids = list(dict.fromkeys(world_snapshot.claimed_prop_ids or []))
        spawned_props = list(world_snapshot.spawned_props or [])
        search_depths = dict(world_snapshot.location_search_last_turn_depth or {})
        auto_spawned_locs = list(dict.fromkeys(world_snapshot.auto_spawned_prop_location_ids or []))
        met_char_ids = list(dict.fromkeys(world_snapshot.met_character_ids or []))
        edge_block_overrides = coerce_edge_block_overrides(
            getattr(world_snapshot, "edge_block_overrides", None) or {}
        )

        if parent_turn_id is not None:
            parent_ws = conn.execute(
                """
                SELECT visited_location_ids_json, visited_container_ids_json,
                       revealed_lore_ids_json, revealed_edge_ids_json,
                       edge_block_overrides_json,
                       revealed_prop_ids_json, claimed_prop_ids_json,
                       spawned_props_json, location_search_last_turn_depth_json,
                       auto_spawned_prop_location_ids_json, met_character_ids_json
                FROM world_state_snapshots WHERE turn_id = ?
                """,
                (parent_turn_id,),
            ).fetchone()
            if parent_ws:
                p_keys = parent_ws.keys()
                if not world_snapshot.visited_location_ids and parent_ws["visited_location_ids_json"]:
                    visited_ids = cls._merge_unique_str_list(
                        None, parent_ws["visited_location_ids_json"]
                    )
                    if world_snapshot.active_location_id and world_snapshot.active_location_id not in visited_ids:
                        visited_ids.append(world_snapshot.active_location_id)

                visited_container_ids = cls._merge_unique_str_list(
                    world_snapshot.visited_container_ids, parent_ws["visited_container_ids_json"]
                )
                if not world_snapshot.revealed_lore_ids and "revealed_lore_ids_json" in p_keys:
                    revealed_lore_ids = cls._merge_unique_str_list(None, parent_ws["revealed_lore_ids_json"])
                if not world_snapshot.revealed_edge_ids and "revealed_edge_ids_json" in p_keys:
                    revealed_edge_ids = cls._merge_unique_str_list(None, parent_ws["revealed_edge_ids_json"])
                if (
                    not edge_block_overrides
                    and "edge_block_overrides_json" in p_keys
                    and parent_ws["edge_block_overrides_json"]
                ):
                    try:
                        edge_block_overrides = coerce_edge_block_overrides(
                            json.loads(parent_ws["edge_block_overrides_json"] or "{}")
                        )
                    except Exception:
                        edge_block_overrides = {}
                if not world_snapshot.revealed_prop_ids and "revealed_prop_ids_json" in p_keys:
                    revealed_prop_ids = cls._merge_unique_str_list(None, parent_ws["revealed_prop_ids_json"])
                if not world_snapshot.claimed_prop_ids and "claimed_prop_ids_json" in p_keys:
                    claimed_prop_ids = cls._merge_unique_str_list(None, parent_ws["claimed_prop_ids_json"])
                if not world_snapshot.spawned_props and "spawned_props_json" in p_keys and parent_ws["spawned_props_json"]:
                    try:
                        parent_spawned = [
                            SpawnedLocationProp.model_validate(sp)
                            for sp in json.loads(parent_ws["spawned_props_json"] or "[]")
                        ]
                    except Exception:
                        parent_spawned = []
                    spawned_props = _merge_spawned_props(parent_spawned, spawned_props)
                if (
                    not world_snapshot.location_search_last_turn_depth
                    and "location_search_last_turn_depth_json" in p_keys
                    and parent_ws["location_search_last_turn_depth_json"]
                ):
                    try:
                        raw_sd = json.loads(parent_ws["location_search_last_turn_depth_json"] or "{}")
                        if isinstance(raw_sd, dict):
                            search_depths = {**{str(k): int(v) for k, v in raw_sd.items()}, **search_depths}
                    except Exception:
                        pass
                if not world_snapshot.auto_spawned_prop_location_ids and "auto_spawned_prop_location_ids_json" in p_keys:
                    auto_spawned_locs = cls._merge_unique_str_list(
                        None, parent_ws["auto_spawned_prop_location_ids_json"]
                    )
                if "met_character_ids_json" in p_keys:
                    met_char_ids = cls._merge_unique_str_list(
                        world_snapshot.met_character_ids,
                        parent_ws["met_character_ids_json"],
                        always_union=True,
                    )

        conn.execute(
            """
            INSERT INTO world_state_snapshots (
                turn_id, world_timestamp, active_location_id, scene_flags_json,
                campaign_elapsed_minutes, visited_location_ids_json, visited_container_ids_json,
                revealed_lore_ids_json, revealed_edge_ids_json, edge_block_overrides_json,
                revealed_prop_ids_json, claimed_prop_ids_json, spawned_props_json,
                location_search_last_turn_depth_json, auto_spawned_prop_location_ids_json,
                parties_json, met_character_ids_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                turn_id,
                world_snapshot.world_timestamp,
                world_snapshot.active_location_id,
                json.dumps(world_snapshot.scene_flags),
                int(world_snapshot.campaign_elapsed_minutes),
                json.dumps(visited_ids),
                json.dumps(visited_container_ids),
                json.dumps(revealed_lore_ids),
                json.dumps(revealed_edge_ids),
                json.dumps(edge_block_overrides),
                json.dumps(revealed_prop_ids),
                json.dumps(claimed_prop_ids),
                json.dumps([sp.model_dump() for sp in spawned_props]),
                json.dumps(search_depths),
                json.dumps(auto_spawned_locs),
                json.dumps([p.model_dump() for p in world_snapshot.parties]),
                json.dumps(met_char_ids),
            ),
        )

    @staticmethod
    def _carry_forward_parent_turn_states_conn(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        parent_turn_id: str,
        campaign_id: str | None = None,
        persona_char_id: str | None,
        active_pov_id: str | None,
        world_snapshot: WorldStateSnapshot | None,
        states_by_char: dict[str, CharacterStateSnapshot],
    ) -> None:
        for cid, st in list(states_by_char.items()):
            if st.join_meta is not None and st.join_meta.arrival_cue_pending:
                states_by_char[cid] = st.model_copy(
                    update={"join_meta": st.join_meta.without_pending_arrival_cue()}
                )

        parent_pts = conn.execute(
            """
            SELECT equipped_json, inventory_json, physical_stance, physical_context,
                   player_bypass_blocked_links_json
            FROM persona_turn_states WHERE turn_id = ?
            """,
            (parent_turn_id,),
        ).fetchone()
        pb_json = "[]"
        if parent_pts:
            pts_keys = parent_pts.keys()
            pb_json = (
                parent_pts["player_bypass_blocked_links_json"]
                if "player_bypass_blocked_links_json" in pts_keys
                and parent_pts["player_bypass_blocked_links_json"]
                else "[]"
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO persona_turn_states (
                    turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                    player_bypass_blocked_links_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    parent_pts["equipped_json"],
                    parent_pts["inventory_json"],
                    normalize_physical_stance(
                        parent_pts["physical_stance"] if "physical_stance" in pts_keys else "unspecified"
                    ),
                    sanitize_physical_context(
                        parent_pts["physical_context"] if "physical_context" in pts_keys else ""
                    ),
                    pb_json,
                ),
            )

        eff_campaign_id = campaign_id
        if eff_campaign_id is None:
            p_row = conn.execute(
                "SELECT campaign_id FROM turn_nodes WHERE id = ?",
                (parent_turn_id,),
            ).fetchone()
            eff_campaign_id = str(p_row["campaign_id"]) if p_row else None
        retired_char_ids: set[str] = set()
        if eff_campaign_id:
            ret_rows = conn.execute(
                """
                SELECT character_id, is_retired, retired_at_turn_id
                FROM campaign_characters
                WHERE campaign_id = ? AND is_retired = 1
                """,
                (eff_campaign_id,),
            ).fetchall()
            if ret_rows:
                valid_branch_turn_ids = load_active_branch_turn_ids_conn(
                    conn, eff_campaign_id, parent_turn_id
                )
                retired_char_ids = {
                    str(r["character_id"])
                    for r in ret_rows
                    if is_character_retired_on_branch(
                        r["is_retired"], r["retired_at_turn_id"], valid_branch_turn_ids
                    )
                }

        parent_cs_rows = conn.execute(
            "SELECT * FROM character_states WHERE turn_id = ?", (parent_turn_id,)
        ).fetchall()
        for pcs in parent_cs_rows:
            cid = pcs["character_id"]
            if cid in states_by_char or (cid in retired_char_ids and cid != active_pov_id):
                continue
            carried = _row_to_character_snapshot(
                pcs,
                turn_id=turn_id,
                character_id=cid,
                clear_pending_arrival_cue=True,
                persona_character_id=persona_char_id,
                legacy_persona_bypass_json=(pb_json if cid == persona_char_id else None),
            )
            if world_snapshot is not None and active_pov_id and cid == active_pov_id:
                snap_disc = CharacterDiscoveredState(
                    visited_location_ids=list(world_snapshot.visited_location_ids),
                    visited_container_ids=list(world_snapshot.visited_container_ids),
                    revealed_lore_ids=list(world_snapshot.revealed_lore_ids),
                    revealed_edge_ids=list(world_snapshot.revealed_edge_ids),
                    revealed_prop_ids=list(world_snapshot.revealed_prop_ids),
                    met_character_ids=list(world_snapshot.met_character_ids),
                )
                carried = carried.model_copy(
                    update={
                        "current_location_id": world_snapshot.active_location_id,
                        "discovered_state": merge_discovered_states(
                            carried.discovered_state, snap_disc
                        ),
                    }
                )
            if carried.paused_transit_from_location_id is not None:
                carried = carried.model_copy(
                    update={"paused_transit_from_location_id": None}
                )
            states_by_char[cid] = carried

    @staticmethod
    def _validate_existing_pov_actor_id_conn(
        conn: sqlite3.Connection,
        pov_actor_id: str | None,
    ) -> str | None:
        clean = (pov_actor_id or "").strip() or None
        if not clean:
            return None
        row = conn.execute(
            "SELECT 1 FROM characters WHERE id = ?",
            (clean,),
        ).fetchone()
        return clean if row is not None else None

    @staticmethod
    def _insert_character_state_row_conn(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        campaign_id: str,
        persona_char_id: str | None,
        st: CharacterStateSnapshot,
        now: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan, relationship_notes_json,
                equipped_json, inventory_json, unlocked_persona_keys_json,
                persona_knowledge_provenance_json, affective_state_json,
                physical_stance, physical_context, arc_objective_json,
                movement_plan_json, join_meta_json,
                bypass_blocked_links_json, discovered_state_json,
                actor_disclosures_json, actor_disclosure_provenance_json,
                autonomy_stance, handover_seeded_at_turn_id, paused_transit_from_location_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                dump_items_json(st.equipped),
                dump_items_json(st.inventory),
                json.dumps(st.unlocked_persona_keys),
                _dump_provenance_json(st.persona_knowledge_provenance),
                _dump_care_state_json(st.care_state),
                normalize_physical_stance(st.physical_stance),
                sanitize_physical_context(st.physical_context),
                _dump_arc_objective_json(st.arc_objective),
                _dump_movement_plan_json(st.movement_plan),
                _dump_join_meta_json(st.join_meta),
                json.dumps([ov.model_dump() for ov in st.bypass_blocked_links]),
                st.discovered_state.model_dump_json(),
                json.dumps(st.actor_disclosures),
                _dump_provenance_json(st.actor_disclosure_provenance),
                st.autonomy_stance,
                st.handover_seeded_at_turn_id,
                st.paused_transit_from_location_id,
            ),
        )
        if persona_char_id is None or st.character_id != persona_char_id:
            conn.execute(
                """
                INSERT OR IGNORE INTO campaign_characters (
                    campaign_id, character_id, joined_at_turn_id, created_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (campaign_id, st.character_id, turn_id, now),
            )

    @classmethod
    def _persist_turn_persona_and_character_states_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        campaign_id: str,
        parent_turn_id: str | None,
        character_state: CharacterStateSnapshot | None,
        extra_character_states: list[CharacterStateSnapshot] | None,
        now: str,
        world_snapshot: WorldStateSnapshot | None = None,
        pov_actor_id: str | None = None,
    ) -> None:
        """Carry forward parent persona/character states and persist all character_states rows."""
        camp_row = conn.execute(
            "SELECT persona_character_id, active_pov_actor_id FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
        camp_keys = camp_row.keys() if camp_row else ()
        persona_char_id = (
            str(camp_row["persona_character_id"]).strip() or None
            if camp_row and "persona_character_id" in camp_keys and camp_row["persona_character_id"]
            else None
        )
        active_pov_id = resolve_turn_pov_actor_id(
            pov_actor_id,
            persona_character_id=persona_char_id,
            fallback_active_pov_actor_id=(
                str(camp_row["active_pov_actor_id"]).strip() or None
                if camp_row and "active_pov_actor_id" in camp_keys and camp_row["active_pov_actor_id"]
                else None
            ),
        )

        states_by_char: dict[str, CharacterStateSnapshot] = (
            {character_state.character_id: character_state}
            if character_state is not None
            else {}
        )
        for st in extra_character_states or []:
            states_by_char[st.character_id] = st
        explicit_char_ids = set(states_by_char.keys())

        if parent_turn_id is not None:
            cls._carry_forward_parent_turn_states_conn(
                conn,
                turn_id=turn_id,
                parent_turn_id=parent_turn_id,
                campaign_id=campaign_id,
                persona_char_id=persona_char_id,
                active_pov_id=active_pov_id,
                world_snapshot=world_snapshot,
                states_by_char=states_by_char,
            )

        if (
            world_snapshot is not None
            and active_pov_id
            and active_pov_id in explicit_char_ids
        ):
            pov_loc_id = states_by_char[active_pov_id].current_location_id
            parent_pov_loc_id: str | None = None
            if parent_turn_id is not None:
                p_ws_row = conn.execute(
                    "SELECT active_location_id FROM world_state_snapshots WHERE turn_id = ?",
                    (parent_turn_id,),
                ).fetchone()
                p_cs_row = conn.execute(
                    "SELECT current_location_id FROM character_states WHERE turn_id = ? AND character_id = ?",
                    (parent_turn_id, active_pov_id),
                ).fetchone()
                parent_pov_loc_id = (
                    p_cs_row["current_location_id"]
                    if p_cs_row
                    else (p_ws_row["active_location_id"] if p_ws_row else None)
                )
            if (
                parent_pov_loc_id is not None
                and world_snapshot.active_location_id != parent_pov_loc_id
                and pov_loc_id == parent_pov_loc_id
            ):
                # Legacy caller moved world_snapshot.active_location_id without updating POV state
                states_by_char[active_pov_id] = states_by_char[active_pov_id].model_copy(
                    update={"current_location_id": world_snapshot.active_location_id}
                )
            elif pov_loc_id and pov_loc_id != world_snapshot.active_location_id:
                conn.execute(
                    "UPDATE world_state_snapshots SET active_location_id = ? WHERE turn_id = ?",
                    (pov_loc_id, turn_id),
                )

        for st in states_by_char.values():
            cls._insert_character_state_row_conn(
                conn,
                turn_id=turn_id,
                campaign_id=campaign_id,
                persona_char_id=persona_char_id,
                st=st,
                now=now,
            )

    def save_turn_node(
        self,
        *,
        turn_id: str,
        campaign_id: str,
        parent_turn_id: str | None,
        depth_index: int,
        user_message: str,
        actor_id: str,
        raw_prose: str,
        cognition: CognitionBlock,
        cognitions: dict[str, CognitionBlock] | None = None,
        cognition_character_names: dict[str, str] | None = None,
        whispers: list[CharacterWhisper] | None = None,
        pre_turn: PreTurnAnalysis,
        world_snapshot: WorldStateSnapshot,
        character_state: CharacterStateSnapshot | None = None,
        recalled_items: list[RecalledMemoryItem],
        post_turn: PostTurnStateDelta | None = None,
        extra_character_states: list[CharacterStateSnapshot] | None = None,
        pov_actor_id: str | None = None,
        telemetry: TurnTelemetry | None = None,
        routing: TurnRoutingDecision | None = None,
    ) -> TurnNodeRecord:
        """Persist a new turn node + snapshots and advance campaign active_leaf_turn_id."""
        now = utc_now_iso()
        eff_cognitions = (
            cognitions
            if cognitions is not None
            else (
                {actor_id: cognition}
                if actor_id not in NON_CHARACTER_ACTORS and not cognition.skipped
                else {}
            )
        )
        cognitions_payload = {
            "cognitions": {cid: c.model_dump() for cid, c in eff_cognitions.items()},
            "character_names": cognition_character_names or {},
        }
        whispers_payload = json.dumps([w.model_dump() for w in whispers]) if whispers else None
        conn = self._connect()
        try:
            camp_pov_row = conn.execute(
                "SELECT persona_character_id, active_pov_actor_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            camp_pov_keys = camp_pov_row.keys() if camp_pov_row else ()
            eff_pov_actor_id = resolve_turn_pov_actor_id(
                pov_actor_id,
                persona_character_id=(
                    camp_pov_row["persona_character_id"]
                    if camp_pov_row and "persona_character_id" in camp_pov_keys
                    else None
                ),
                fallback_active_pov_actor_id=(
                    camp_pov_row["active_pov_actor_id"]
                    if camp_pov_row and "active_pov_actor_id" in camp_pov_keys
                    else None
                ),
            )
            eff_pov_actor_id = self._validate_existing_pov_actor_id_conn(
                conn, eff_pov_actor_id
            )
            conn.execute(
                """
                INSERT INTO turn_nodes (
                    id, campaign_id, parent_turn_id, depth_index, user_message,
                    actor_id, pov_actor_id, raw_prose, cognition_json, cognitions_json, whispers_json, pre_turn_json,
                    post_turn_json, recalled_items_json, telemetry_json, routing_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    campaign_id,
                    parent_turn_id,
                    depth_index,
                    user_message,
                    actor_id,
                    eff_pov_actor_id,
                    raw_prose,
                    cognition.model_dump_json(),
                    json.dumps(cognitions_payload),
                    whispers_payload,
                    pre_turn.model_dump_json(),
                    post_turn.model_dump_json() if post_turn else None,
                    json.dumps([item.model_dump() for item in recalled_items]),
                    telemetry.model_dump_json() if telemetry else None,
                    routing.model_dump_json() if routing else None,
                    now,
                ),
            )
            self._build_turn_world_snapshot_row_conn(
                conn, turn_id=turn_id, parent_turn_id=parent_turn_id, world_snapshot=world_snapshot
            )
            self._persist_turn_persona_and_character_states_conn(
                conn,
                turn_id=turn_id,
                campaign_id=campaign_id,
                parent_turn_id=parent_turn_id,
                character_state=character_state,
                extra_character_states=extra_character_states,
                now=now,
                world_snapshot=world_snapshot,
                pov_actor_id=eff_pov_actor_id,
            )
            conn.execute(
                "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
                (turn_id, campaign_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_turn_node(turn_id)

    def save_fast_travel_turn(
        self,
        *,
        turn_id: str,
        campaign_id: str,
        parent_turn_id: str,
        depth_index: int,
        user_message: str,
        pre_turn: PreTurnAnalysis,
        post_turn: PostTurnStateDelta,
        world_snapshot: WorldStateSnapshot,
        extra_character_states: list[CharacterStateSnapshot],
        updated_persona_turn_state: PersonaTurnStateSnapshot | None = None,
        appointment_history_rows: Sequence[Mapping[str, Any]] | None = None,
        pov_actor_id: str | None = None,
    ) -> TurnNodeRecord:
        """Atomically persist a finalized `__fast_travel__` turn node and all side-effect rows."""
        now = utc_now_iso()
        cognition = CognitionBlock(
            feeling="Neutral",
            want="Complete fast-track exit traversal",
            plan="Bypass LLM turn generation.",
            skipped=True,
        )
        cognitions_payload = {"cognitions": {}, "character_names": {}}
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            camp_pov_row = conn.execute(
                "SELECT persona_character_id, active_pov_actor_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            camp_pov_keys = camp_pov_row.keys() if camp_pov_row else ()
            ft_persona_char_id = (
                camp_pov_row["persona_character_id"]
                if camp_pov_row and "persona_character_id" in camp_pov_keys
                else None
            )
            eff_pov_actor_id = resolve_turn_pov_actor_id(
                pov_actor_id,
                persona_character_id=ft_persona_char_id,
                fallback_active_pov_actor_id=(
                    camp_pov_row["active_pov_actor_id"]
                    if camp_pov_row and "active_pov_actor_id" in camp_pov_keys
                    else None
                ),
            )
            eff_pov_actor_id = self._validate_existing_pov_actor_id_conn(
                conn, eff_pov_actor_id
            )
            conn.execute(
                """
                INSERT INTO turn_nodes (
                    id, campaign_id, parent_turn_id, depth_index, user_message,
                    actor_id, pov_actor_id, raw_prose, cognition_json, cognitions_json, whispers_json,
                    pre_turn_json, post_turn_json, recalled_items_json,
                    telemetry_json, routing_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    campaign_id,
                    parent_turn_id,
                    depth_index,
                    user_message,
                    "__fast_travel__",
                    eff_pov_actor_id,
                    "",
                    cognition.model_dump_json(),
                    json.dumps(cognitions_payload),
                    None,
                    pre_turn.model_dump_json(),
                    post_turn.model_dump_json(),
                    "[]",
                    None,
                    None,
                    now,
                ),
            )
            self._build_turn_world_snapshot_row_conn(
                conn, turn_id=turn_id, parent_turn_id=parent_turn_id, world_snapshot=world_snapshot
            )
            self._persist_turn_persona_and_character_states_conn(
                conn,
                turn_id=turn_id,
                campaign_id=campaign_id,
                parent_turn_id=parent_turn_id,
                character_state=None,
                extra_character_states=extra_character_states,
                now=now,
                world_snapshot=world_snapshot,
                pov_actor_id=eff_pov_actor_id,
            )
            if updated_persona_turn_state is not None:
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
                        json.dumps([it.model_dump() for it in updated_persona_turn_state.equipped]),
                        json.dumps([it.model_dump() for it in updated_persona_turn_state.inventory]),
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
            if appointment_history_rows:
                AppointmentHistoryMixin.upsert_appointment_history_rows_conn(
                    conn,
                    campaign_id=campaign_id,
                    turn_id=turn_id,
                    rows=appointment_history_rows,
                )
            conn.execute(
                "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
                (turn_id, campaign_id),
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

        return self.get_turn_node(turn_id)
