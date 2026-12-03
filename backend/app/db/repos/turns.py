"""Turn tree persistence, episodic chunks, branch checkout, and state bundles."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import uuid
import numpy as np
from app.db.vector_store import combine_entry_text, embed_text
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.db.repos.chapters import ChapterBoundaryConflictError
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    coerce_item_list,
    dump_items_json,
)
from app.schemas.party import PartyRecord
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.routing import TurnRoutingDecision
from app.schemas.telemetry import TurnTelemetry
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    CampaignTurnDelta,
    CharacterWhisper,
    EpisodicChunkRecord,
    PostTurnStateDelta,
    PreTurnAnalysis,
    RecalledMemoryItem,
    SpawnedLocationProp,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdge, LocationNode, LocationProp, is_edge_revealed
from app.db.repos.base import (
    UNSET,
    _dump_arc_objective_json,
    _parse_arc_objective_json,
    _dump_join_meta_json,
    _parse_join_meta_json,
    _dump_movement_plan_json,
    _parse_movement_plan_json,
    _parse_care_state_json,
    _dump_care_state_json,
    _dump_provenance_json,
    _merge_live_clerk_state_items,
    _prune_vector_superseded_turn_ids,
    utc_now_iso,
)


def resolve_effective_location_props(
    location: LocationNode,
    world_snapshot: WorldStateSnapshot | None,
    *,
    include_hidden: bool = True,
    preserve_hidden_flag: bool = False,
) -> list[LocationProp]:
    """Resolve unclaimed effective LocationProps for a Level 0 location against a branch snapshot."""
    base_props = list(getattr(location, "props", None) or [])
    if world_snapshot is None:
        return [p for p in base_props if include_hidden or not p.is_hidden]

    claimed_set = set(world_snapshot.claimed_prop_ids or [])
    revealed_set = set(world_snapshot.revealed_prop_ids or [])
    spawned_by_id: dict[str, LocationProp] = {}
    for sp in world_snapshot.spawned_props or []:
        if sp.location_id == location.id:
            spawned_by_id[sp.id] = LocationProp(
                id=sp.id,
                name=sp.name,
                note=sp.note,
                flags=list(sp.flags),
                lore_id=sp.lore_id,
                is_hidden=sp.is_hidden,
                auto_spawned=sp.auto_spawned,
            )

    merged: list[LocationProp] = []
    for p in base_props:
        candidate = spawned_by_id.pop(p.id, p)
        if candidate.id in claimed_set:
            continue
        eff_hidden = bool(candidate.is_hidden) and (candidate.id not in revealed_set)
        if not include_hidden and eff_hidden:
            continue
        out_hidden = bool(candidate.is_hidden) if preserve_hidden_flag else eff_hidden
        merged.append(candidate.model_copy(update={"is_hidden": out_hidden}))

    for sp_prop in spawned_by_id.values():
        if sp_prop.id in claimed_set:
            continue
        eff_hidden = bool(sp_prop.is_hidden) and (sp_prop.id not in revealed_set)
        if not include_hidden and eff_hidden:
            continue
        out_hidden = bool(sp_prop.is_hidden) if preserve_hidden_flag else eff_hidden
        merged.append(sp_prop.model_copy(update={"is_hidden": out_hidden}))

    return merged


def _redact_unrevealed_props_from_location(
    loc: LocationNode,
    revealed_prop_ids: set[str],
) -> LocationNode:
    """Strip unrevealed hidden props from a LocationNode before returning to non-GM players."""
    raw_props = getattr(loc, "props", None) or []
    if not raw_props:
        return loc
    visible_props = [
        p for p in raw_props if not p.is_hidden or p.id in revealed_prop_ids
    ]
    if len(visible_props) == len(raw_props):
        return loc
    return loc.model_copy(update={"props": visible_props})


def _merge_spawned_props(
    existing: list[SpawnedLocationProp],
    incoming: list[SpawnedLocationProp],
) -> list[SpawnedLocationProp]:
    merged_by_id: dict[str, SpawnedLocationProp] = {p.id: p for p in existing}
    for p in incoming:
        merged_by_id[p.id] = p
    return list(merged_by_id.values())


class TurnsBranchesMixin:
    """Turn tree persistence, episodic chunks, branch checkout, and state bundles."""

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
        character_state: CharacterStateSnapshot,
        recalled_items: list[RecalledMemoryItem],
        post_turn: PostTurnStateDelta | None = None,
        extra_character_states: list[CharacterStateSnapshot] | None = None,
        telemetry: TurnTelemetry | None = None,
        routing: TurnRoutingDecision | None = None,
    ) -> TurnNodeRecord:
        """Persist a new turn node + snapshots and advance campaign active_leaf_turn_id."""
        now = utc_now_iso()
        eff_cognitions = cognitions if cognitions is not None else (
            {actor_id: cognition}
            if actor_id not in ("__narrator__", "__arrival__", "__solo__") and not cognition.skipped
            else {}
        )
        cognitions_payload = {
            "cognitions": {cid: c.model_dump() for cid, c in eff_cognitions.items()},
            "character_names": cognition_character_names or {},
        }
        whispers_payload = (
            json.dumps([w.model_dump() for w in whispers])
            if whispers
            else None
        )
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO turn_nodes (
                    id, campaign_id, parent_turn_id, depth_index, user_message,
                    actor_id, raw_prose, cognition_json, cognitions_json, whispers_json, pre_turn_json,
                    post_turn_json, recalled_items_json, telemetry_json, routing_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    campaign_id,
                    parent_turn_id,
                    depth_index,
                    user_message,
                    actor_id,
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
            visited_ids = list(
                dict.fromkeys(
                    [
                        *(world_snapshot.visited_location_ids or []),
                        *(
                            [world_snapshot.active_location_id]
                            if world_snapshot.active_location_id
                            else []
                        ),
                    ]
                )
            )
            visited_container_ids = list(
                dict.fromkeys(world_snapshot.visited_container_ids or [])
            )
            revealed_lore_ids = list(
                dict.fromkeys(world_snapshot.revealed_lore_ids or [])
            )
            revealed_edge_ids = list(
                dict.fromkeys(world_snapshot.revealed_edge_ids or [])
            )
            revealed_prop_ids = list(
                dict.fromkeys(world_snapshot.revealed_prop_ids or [])
            )
            claimed_prop_ids = list(
                dict.fromkeys(world_snapshot.claimed_prop_ids or [])
            )
            spawned_props = list(world_snapshot.spawned_props or [])
            search_depths = dict(world_snapshot.location_search_last_turn_depth or {})
            auto_spawned_locs = list(
                dict.fromkeys(world_snapshot.auto_spawned_prop_location_ids or [])
            )
            if parent_turn_id is not None and (
                not world_snapshot.visited_location_ids
                or not world_snapshot.visited_container_ids
                or not world_snapshot.revealed_lore_ids
                or not world_snapshot.revealed_edge_ids
                or not world_snapshot.revealed_prop_ids
                or not world_snapshot.claimed_prop_ids
                or not world_snapshot.spawned_props
                or not world_snapshot.location_search_last_turn_depth
                or not world_snapshot.auto_spawned_prop_location_ids
            ):
                parent_ws = conn.execute(
                    """
                    SELECT visited_location_ids_json, visited_container_ids_json,
                           revealed_lore_ids_json, revealed_edge_ids_json,
                           revealed_prop_ids_json, claimed_prop_ids_json,
                           spawned_props_json, location_search_last_turn_depth_json,
                           auto_spawned_prop_location_ids_json
                    FROM world_state_snapshots WHERE turn_id = ?
                    """,
                    (parent_turn_id,),
                ).fetchone()
                if parent_ws:
                    p_ws_keys = parent_ws.keys()
                    if not world_snapshot.visited_location_ids and parent_ws["visited_location_ids_json"]:
                        try:
                            parent_visited = json.loads(parent_ws["visited_location_ids_json"] or "[]")
                        except Exception:
                            parent_visited = []
                        visited_ids = list(dict.fromkeys([*parent_visited, *visited_ids]))
                    if not world_snapshot.visited_container_ids and parent_ws["visited_container_ids_json"]:
                        try:
                            parent_conts = json.loads(parent_ws["visited_container_ids_json"] or "[]")
                        except Exception:
                            parent_conts = []
                        visited_container_ids = list(dict.fromkeys([*parent_conts, *visited_container_ids]))
                    if (
                        not world_snapshot.revealed_lore_ids
                        and "revealed_lore_ids_json" in p_ws_keys
                        and parent_ws["revealed_lore_ids_json"]
                    ):
                        try:
                            parent_revealed = json.loads(parent_ws["revealed_lore_ids_json"] or "[]")
                        except Exception:
                            parent_revealed = []
                        revealed_lore_ids = list(dict.fromkeys([*parent_revealed, *revealed_lore_ids]))
                    if (
                        not world_snapshot.revealed_edge_ids
                        and "revealed_edge_ids_json" in p_ws_keys
                        and parent_ws["revealed_edge_ids_json"]
                    ):
                        try:
                            parent_rev_edges = json.loads(parent_ws["revealed_edge_ids_json"] or "[]")
                        except Exception:
                            parent_rev_edges = []
                        revealed_edge_ids = list(dict.fromkeys([*parent_rev_edges, *revealed_edge_ids]))
                    if (
                        not world_snapshot.revealed_prop_ids
                        and "revealed_prop_ids_json" in p_ws_keys
                        and parent_ws["revealed_prop_ids_json"]
                    ):
                        try:
                            parent_rev_props = json.loads(parent_ws["revealed_prop_ids_json"] or "[]")
                        except Exception:
                            parent_rev_props = []
                        revealed_prop_ids = list(dict.fromkeys([*parent_rev_props, *revealed_prop_ids]))
                    if (
                        not world_snapshot.claimed_prop_ids
                        and "claimed_prop_ids_json" in p_ws_keys
                        and parent_ws["claimed_prop_ids_json"]
                    ):
                        try:
                            parent_claimed_props = json.loads(parent_ws["claimed_prop_ids_json"] or "[]")
                        except Exception:
                            parent_claimed_props = []
                        claimed_prop_ids = list(dict.fromkeys([*parent_claimed_props, *claimed_prop_ids]))
                    if (
                        not world_snapshot.spawned_props
                        and "spawned_props_json" in p_ws_keys
                        and parent_ws["spawned_props_json"]
                    ):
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
                        and "location_search_last_turn_depth_json" in p_ws_keys
                        and parent_ws["location_search_last_turn_depth_json"]
                    ):
                        try:
                            raw_sd = json.loads(parent_ws["location_search_last_turn_depth_json"] or "{}")
                            if isinstance(raw_sd, dict):
                                search_depths = {
                                    **{str(k): int(v) for k, v in raw_sd.items()},
                                    **search_depths,
                                }
                        except Exception:
                            pass
                    if (
                        not world_snapshot.auto_spawned_prop_location_ids
                        and "auto_spawned_prop_location_ids_json" in p_ws_keys
                        and parent_ws["auto_spawned_prop_location_ids_json"]
                    ):
                        try:
                            parent_auto_locs = json.loads(
                                parent_ws["auto_spawned_prop_location_ids_json"] or "[]"
                            )
                        except Exception:
                            parent_auto_locs = []
                        auto_spawned_locs = list(
                            dict.fromkeys([*parent_auto_locs, *auto_spawned_locs])
                        )

            conn.execute(
                """
                INSERT INTO world_state_snapshots (
                    turn_id, world_timestamp, active_location_id, scene_flags_json,
                    campaign_elapsed_minutes, visited_location_ids_json, visited_container_ids_json,
                    revealed_lore_ids_json, revealed_edge_ids_json,
                    revealed_prop_ids_json, claimed_prop_ids_json, spawned_props_json,
                    location_search_last_turn_depth_json, auto_spawned_prop_location_ids_json,
                    parties_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    json.dumps(revealed_prop_ids),
                    json.dumps(claimed_prop_ids),
                    json.dumps([sp.model_dump() for sp in spawned_props]),
                    json.dumps(search_depths),
                    json.dumps(auto_spawned_locs),
                    json.dumps([p.model_dump() for p in world_snapshot.parties]),
                ),
            )

            states_by_char: dict[str, CharacterStateSnapshot] = {
                character_state.character_id: character_state
            }
            for st in extra_character_states or []:
                states_by_char[st.character_id] = st
            if parent_turn_id is not None:
                for cid, st in list(states_by_char.items()):
                    if st.join_meta is not None and st.join_meta.arrival_cue_pending:
                        states_by_char[cid] = st.model_copy(
                            update={"join_meta": st.join_meta.without_pending_arrival_cue()}
                        )

            if parent_turn_id is not None:
                parent_pts = conn.execute(
                    """
                    SELECT equipped_json, inventory_json, physical_stance, physical_context
                    FROM persona_turn_states WHERE turn_id = ?
                    """,
                    (parent_turn_id,),
                ).fetchone()
                if parent_pts:
                    pts_keys = parent_pts.keys()
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO persona_turn_states (
                            turn_id, equipped_json, inventory_json, physical_stance, physical_context
                        )
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            turn_id,
                            parent_pts["equipped_json"],
                            parent_pts["inventory_json"],
                            normalize_physical_stance(
                                parent_pts["physical_stance"]
                                if "physical_stance" in pts_keys
                                else "unspecified"
                            ),
                            sanitize_physical_context(
                                parent_pts["physical_context"]
                                if "physical_context" in pts_keys
                                else ""
                            ),
                        ),
                    )

                parent_cs_rows = conn.execute(
                    "SELECT * FROM character_states WHERE turn_id = ?",
                    (parent_turn_id,),
                ).fetchall()
                for pcs in parent_cs_rows:
                    cid = pcs["character_id"]
                    if cid not in states_by_char:
                        pcs_keys = pcs.keys()
                        states_by_char[cid] = CharacterStateSnapshot(
                            turn_id=turn_id,
                            character_id=cid,
                            current_location_id=pcs["current_location_id"],
                            mood_label=pcs["mood_label"],
                            valence=pcs["valence"],
                            arousal=pcs["arousal"],
                            active_want=pcs["active_want"],
                            active_plan=pcs["active_plan"],
                            relationship_notes=json.loads(pcs["relationship_notes_json"] or "{}"),
                            equipped=json.loads(pcs["equipped_json"] or "[]")
                            if "equipped_json" in pcs_keys
                            else [],
                            inventory=json.loads(pcs["inventory_json"] or "[]")
                            if "inventory_json" in pcs_keys
                            else [],
                            unlocked_persona_keys=(
                                json.loads(pcs["unlocked_persona_keys_json"] or "[]")
                                if "unlocked_persona_keys_json" in pcs_keys
                                else []
                            ),
                            persona_knowledge_provenance=(
                                json.loads(pcs["persona_knowledge_provenance_json"] or "{}")
                                if "persona_knowledge_provenance_json" in pcs_keys
                                else {}
                            ),
                            care_state=_parse_care_state_json(
                                pcs["affective_state_json"]
                                if "affective_state_json" in pcs_keys
                                else None
                            ),
                            physical_stance=normalize_physical_stance(
                                pcs["physical_stance"]
                                if "physical_stance" in pcs_keys
                                else "unspecified"
                            ),
                            physical_context=sanitize_physical_context(
                                pcs["physical_context"]
                                if "physical_context" in pcs_keys
                                else ""
                            ),
                            arc_objective=_parse_arc_objective_json(
                                pcs["arc_objective_json"]
                                if "arc_objective_json" in pcs_keys
                                else None
                            ),
                            movement_plan=_parse_movement_plan_json(
                                pcs["movement_plan_json"]
                                if "movement_plan_json" in pcs_keys
                                else None
                            ),
                            join_meta=(
                                raw_jm.without_pending_arrival_cue()
                                if (
                                    raw_jm := _parse_join_meta_json(
                                        pcs["join_meta_json"]
                                        if "join_meta_json" in pcs_keys
                                        else None
                                    )
                                )
                                is not None
                                else None
                            ),
                        )

            for st in states_by_char.values():
                conn.execute(
                    """
                    INSERT INTO character_states (
                        turn_id, character_id, current_location_id, mood_label,
                        valence, arousal, active_want, active_plan, relationship_notes_json,
                        equipped_json, inventory_json, unlocked_persona_keys_json,
                        persona_knowledge_provenance_json, affective_state_json,
                        physical_stance, physical_context, arc_objective_json,
                        movement_plan_json, join_meta_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    ),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_characters (
                        campaign_id, character_id, joined_at_turn_id, created_at
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (campaign_id, st.character_id, turn_id, now),
                )

            conn.execute(
                "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
                (turn_id, campaign_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_turn_node(turn_id)

    def update_turn_post_clerk(
        self,
        *,
        turn_id: str,
        post_turn: PostTurnStateDelta,
        updated_world_snapshot: WorldStateSnapshot,
        updated_character_state: CharacterStateSnapshot,
        extra_character_states: list[CharacterStateSnapshot] | None = None,
        updated_persona_turn_state: PersonaTurnStateSnapshot | None = None,
    ) -> TurnNodeRecord:
        """Commit Phase 4 Post-Turn Clerk mutations (clock advance, spatial move, affect notes)."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            parent_exists = conn.execute(
                "SELECT 1 FROM turn_nodes WHERE id = ?",
                (turn_id,),
            ).fetchone()
            if not parent_exists:
                conn.rollback()
                raise KeyError(
                    f"Turn node '{turn_id}' was deleted before Phase 5 Clerk commit"
                )
            conn.execute(
                "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
                (post_turn.model_dump_json(), turn_id),
            )
            existing_ws = conn.execute(
                """
                SELECT visited_location_ids_json, visited_container_ids_json,
                       revealed_lore_ids_json, revealed_edge_ids_json,
                       revealed_prop_ids_json, claimed_prop_ids_json,
                       spawned_props_json, location_search_last_turn_depth_json,
                       auto_spawned_prop_location_ids_json
                FROM world_state_snapshots WHERE turn_id = ?
                """,
                (turn_id,),
            ).fetchone()
            existing_visited: list[str] = []
            existing_visited_containers: list[str] = []
            existing_revealed_lore: list[str] = []
            existing_revealed_edges: list[str] = []
            existing_revealed_props: list[str] = []
            existing_claimed_props: list[str] = []
            existing_spawned_props: list[SpawnedLocationProp] = []
            existing_search_depths: dict[str, int] = {}
            existing_auto_spawned_locs: list[str] = []
            ex_ws_keys = existing_ws.keys() if existing_ws else ()
            if existing_ws and existing_ws["visited_location_ids_json"]:
                try:
                    existing_visited = json.loads(existing_ws["visited_location_ids_json"] or "[]")
                except Exception:
                    existing_visited = []
            if existing_ws and existing_ws["visited_container_ids_json"]:
                try:
                    existing_visited_containers = json.loads(
                        existing_ws["visited_container_ids_json"] or "[]"
                    )
                except Exception:
                    existing_visited_containers = []
            if existing_ws and "revealed_lore_ids_json" in ex_ws_keys and existing_ws["revealed_lore_ids_json"]:
                try:
                    existing_revealed_lore = json.loads(existing_ws["revealed_lore_ids_json"] or "[]")
                except Exception:
                    existing_revealed_lore = []
            if existing_ws and "revealed_edge_ids_json" in ex_ws_keys and existing_ws["revealed_edge_ids_json"]:
                try:
                    existing_revealed_edges = json.loads(existing_ws["revealed_edge_ids_json"] or "[]")
                except Exception:
                    existing_revealed_edges = []
            if existing_ws and "revealed_prop_ids_json" in ex_ws_keys and existing_ws["revealed_prop_ids_json"]:
                try:
                    existing_revealed_props = json.loads(existing_ws["revealed_prop_ids_json"] or "[]")
                except Exception:
                    existing_revealed_props = []
            if existing_ws and "claimed_prop_ids_json" in ex_ws_keys and existing_ws["claimed_prop_ids_json"]:
                try:
                    existing_claimed_props = json.loads(existing_ws["claimed_prop_ids_json"] or "[]")
                except Exception:
                    existing_claimed_props = []
            if existing_ws and "spawned_props_json" in ex_ws_keys and existing_ws["spawned_props_json"]:
                try:
                    existing_spawned_props = [
                        SpawnedLocationProp.model_validate(sp)
                        for sp in json.loads(existing_ws["spawned_props_json"] or "[]")
                    ]
                except Exception:
                    existing_spawned_props = []
            if (
                existing_ws
                and "location_search_last_turn_depth_json" in ex_ws_keys
                and existing_ws["location_search_last_turn_depth_json"]
            ):
                try:
                    raw_sd = json.loads(existing_ws["location_search_last_turn_depth_json"] or "{}")
                    if isinstance(raw_sd, dict):
                        existing_search_depths = {str(k): int(v) for k, v in raw_sd.items()}
                except Exception:
                    existing_search_depths = {}
            if (
                existing_ws
                and "auto_spawned_prop_location_ids_json" in ex_ws_keys
                and existing_ws["auto_spawned_prop_location_ids_json"]
            ):
                try:
                    existing_auto_spawned_locs = json.loads(
                        existing_ws["auto_spawned_prop_location_ids_json"] or "[]"
                    )
                except Exception:
                    existing_auto_spawned_locs = []
            merged_visited = list(
                dict.fromkeys(
                    [
                        *existing_visited,
                        *(updated_world_snapshot.visited_location_ids or []),
                        *(
                            [updated_world_snapshot.active_location_id]
                            if updated_world_snapshot.active_location_id
                            else []
                        ),
                    ]
                )
            )
            merged_visited_containers = list(
                dict.fromkeys(
                    [
                        *existing_visited_containers,
                        *(updated_world_snapshot.visited_container_ids or []),
                    ]
                )
            )
            merged_revealed_lore = list(
                dict.fromkeys(
                    [
                        *existing_revealed_lore,
                        *(updated_world_snapshot.revealed_lore_ids or []),
                    ]
                )
            )
            merged_revealed_edges = list(
                dict.fromkeys(
                    [
                        *existing_revealed_edges,
                        *(updated_world_snapshot.revealed_edge_ids or []),
                    ]
                )
            )
            merged_revealed_props = list(
                dict.fromkeys(
                    [
                        *existing_revealed_props,
                        *(updated_world_snapshot.revealed_prop_ids or []),
                    ]
                )
            )
            merged_claimed_props = list(
                dict.fromkeys(
                    [
                        *existing_claimed_props,
                        *(updated_world_snapshot.claimed_prop_ids or []),
                    ]
                )
            )
            merged_spawned_props = _merge_spawned_props(
                existing_spawned_props,
                list(updated_world_snapshot.spawned_props or []),
            )
            merged_search_depths = {
                **existing_search_depths,
                **(updated_world_snapshot.location_search_last_turn_depth or {}),
            }
            merged_auto_spawned_locs = list(
                dict.fromkeys(
                    [
                        *existing_auto_spawned_locs,
                        *(updated_world_snapshot.auto_spawned_prop_location_ids or []),
                    ]
                )
            )
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET world_timestamp = ?, active_location_id = ?, scene_flags_json = ?,
                    campaign_elapsed_minutes = ?, visited_location_ids_json = ?,
                    visited_container_ids_json = ?, revealed_lore_ids_json = ?,
                    revealed_edge_ids_json = ?, revealed_prop_ids_json = ?,
                    claimed_prop_ids_json = ?, spawned_props_json = ?,
                    location_search_last_turn_depth_json = ?,
                    auto_spawned_prop_location_ids_json = ?, parties_json = ?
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
                    json.dumps(merged_revealed_props),
                    json.dumps(merged_claimed_props),
                    json.dumps([sp.model_dump() for sp in merged_spawned_props]),
                    json.dumps(merged_search_depths),
                    json.dumps(merged_auto_spawned_locs),
                    json.dumps([p.model_dump() for p in updated_world_snapshot.parties]),
                    turn_id,
                ),
            )
            if updated_persona_turn_state is not None:
                conn.execute(
                    """
                    INSERT INTO persona_turn_states (
                        turn_id, equipped_json, inventory_json, physical_stance, physical_context
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(turn_id) DO UPDATE SET
                        equipped_json = excluded.equipped_json,
                        inventory_json = excluded.inventory_json,
                        physical_stance = excluded.physical_stance,
                        physical_context = excluded.physical_context
                    """,
                    (
                        turn_id,
                        json.dumps([it.model_dump() for it in updated_persona_turn_state.equipped]),
                        json.dumps([it.model_dump() for it in updated_persona_turn_state.inventory]),
                        normalize_physical_stance(updated_persona_turn_state.physical_stance),
                        sanitize_physical_context(updated_persona_turn_state.physical_context),
                    ),
                )
            for st in [updated_character_state, *(extra_character_states or [])]:
                live_row = conn.execute(
                    "SELECT equipped_json, inventory_json, affective_state_json, join_meta_json FROM character_states WHERE turn_id = ? AND character_id = ?",
                    (turn_id, st.character_id),
                ).fetchone()
                eff_care = st.care_state
                eff_join_meta = st.join_meta
                if live_row:
                    live_eq = coerce_item_list(json.loads(live_row["equipped_json"] or "[]"))
                    live_inv = coerce_item_list(json.loads(live_row["inventory_json"] or "[]"))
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
                        arc_objective_json, movement_plan_json, join_meta_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        join_meta_json = excluded.join_meta_json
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
                    ),
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_turn_node(turn_id)

    def save_episodic_chunk(
        self,
        *,
        campaign_id: str,
        world_id: str,
        character_id: str | None = None,
        start_turn_depth: int,
        end_turn_depth: int,
        leaf_turn_id: str,
        summary_text: str,
        title: str = "",
        synopsis_text: str = "",
        keywords: list[str] | None = None,
        witness_character_ids: list[str] | None = None,
        salience_score: int = 5,
        embedding: np.ndarray | None = None,
    ) -> EpisodicChunkRecord:
        """Persist a compressed episodic summary and index it in the VectorStore with branch anchor."""
        chunk_id = f"ep_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        clean_title = " ".join((title or "").replace("\r", " ").replace("\n", " ").split()).strip()
        clean_synopsis = " ".join((synopsis_text or "").replace("\r", " ").replace("\n", " ").split()).strip()
        if not clean_synopsis and summary_text:
            first_sent = summary_text.strip().split(". ")[0].strip()
            if first_sent and not first_sent.endswith((".", "!", "?")):
                first_sent += "."
            clean_synopsis = first_sent[:220]
        kw_list = [k.strip() for k in (keywords or []) if isinstance(k, str) and k.strip()]
        witness_list = [w.strip() for w in (witness_character_ids or []) if isinstance(w, str) and w.strip()]
        clamped_salience = max(1, min(10, int(salience_score or 5)))
        vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth}"
        if clean_title and not clean_title.lower().startswith("episode turns"):
            vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth} — {clean_title}"

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO episodic_chunks (
                    id, campaign_id, start_turn_depth, end_turn_depth,
                    leaf_turn_id, title, synopsis_text, summary_text,
                    keywords_json, witness_character_ids_json, salience_score, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk_id,
                    campaign_id,
                    start_turn_depth,
                    end_turn_depth,
                    leaf_turn_id,
                    clean_title,
                    clean_synopsis,
                    summary_text,
                    json.dumps(kw_list),
                    json.dumps(witness_list),
                    clamped_salience,
                    now,
                ),
            )
            self.vector_store.upsert_entry(
                entry_id=chunk_id,
                source_type="episodic_chunk",
                world_id=world_id,
                character_id=character_id,
                campaign_id=campaign_id,
                anchor_turn_id=leaf_turn_id,
                title=vec_title,
                content=summary_text,
                keywords=kw_list,
                embedding=embedding,
                conn=conn,
            )
            conn.commit()
        finally:
            conn.close()

        return EpisodicChunkRecord(
            id=chunk_id,
            campaign_id=campaign_id,
            start_turn_depth=start_turn_depth,
            end_turn_depth=end_turn_depth,
            leaf_turn_id=leaf_turn_id,
            title=clean_title,
            synopsis_text=clean_synopsis,
            summary_text=summary_text,
            keywords=kw_list,
            witness_character_ids=witness_list,
            salience_score=clamped_salience,
            created_at=now,
        )

    async def asave_episodic_chunk(
        self,
        *,
        campaign_id: str,
        world_id: str,
        character_id: str | None = None,
        start_turn_depth: int,
        end_turn_depth: int,
        leaf_turn_id: str,
        summary_text: str,
        title: str = "",
        synopsis_text: str = "",
        keywords: list[str] | None = None,
        witness_character_ids: list[str] | None = None,
        salience_score: int = 5,
        embedding: np.ndarray | None = None,
    ) -> EpisodicChunkRecord:
        """Asynchronously compute the embedding using embed_text and persist the episodic chunk."""
        clean_title = " ".join((title or "").replace("\r", " ").replace("\n", " ").split()).strip()
        vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth}"
        if clean_title and not clean_title.lower().startswith("episode turns"):
            vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth} — {clean_title}"
        vec = (
            embedding
            if embedding is not None
            else await embed_text(combine_entry_text(vec_title, summary_text, keywords))
        )
        return self.save_episodic_chunk(
            campaign_id=campaign_id,
            world_id=world_id,
            character_id=character_id,
            start_turn_depth=start_turn_depth,
            end_turn_depth=end_turn_depth,
            leaf_turn_id=leaf_turn_id,
            summary_text=summary_text,
            title=clean_title,
            synopsis_text=synopsis_text,
            keywords=keywords,
            witness_character_ids=witness_character_ids,
            salience_score=salience_score,
            embedding=vec,
        )

    @staticmethod
    def _hydrate_episodic_chunk_row(r: sqlite3.Row) -> EpisodicChunkRecord:
        rkeys = r.keys()
        raw_kw = r["keywords_json"] if "keywords_json" in rkeys and r["keywords_json"] else "[]"
        raw_wit = (
            r["witness_character_ids_json"]
            if "witness_character_ids_json" in rkeys and r["witness_character_ids_json"]
            else "[]"
        )
        try:
            kw_list = [str(k) for k in json.loads(raw_kw) if k]
        except Exception:
            kw_list = []
        try:
            wit_list = [str(w) for w in json.loads(raw_wit) if w]
        except Exception:
            wit_list = []
        raw_salience = (
            r["salience_score"]
            if "salience_score" in rkeys and r["salience_score"] is not None
            else 5
        )
        return EpisodicChunkRecord(
            id=r["id"],
            campaign_id=r["campaign_id"],
            start_turn_depth=r["start_turn_depth"],
            end_turn_depth=r["end_turn_depth"],
            leaf_turn_id=r["leaf_turn_id"],
            title=r["title"] if "title" in rkeys and r["title"] else "",
            synopsis_text=r["synopsis_text"] if "synopsis_text" in rkeys and r["synopsis_text"] else "",
            summary_text=r["summary_text"],
            keywords=kw_list,
            witness_character_ids=wit_list,
            salience_score=max(1, min(10, int(raw_salience))),
            created_at=r["created_at"],
        )

    def list_campaign_episodic_chunks(
        self,
        campaign_id: str,
    ) -> list[EpisodicChunkRecord]:
        """Return all episodic chunks across every timeline branch of a campaign."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT * FROM episodic_chunks
                WHERE campaign_id = ?
                ORDER BY start_turn_depth ASC, created_at ASC
                """,
                (campaign_id,),
            ).fetchall()
        finally:
            conn.close()

        return [self._hydrate_episodic_chunk_row(r) for r in rows]

    def get_branch_episodic_chunks(
        self,
        campaign_id: str,
        valid_turn_ids: set[str],
    ) -> list[EpisodicChunkRecord]:
        """Return all episodic chunks anchored to turns in the active branch ancestor chain."""
        return [
            chunk
            for chunk in self.list_campaign_episodic_chunks(campaign_id)
            if chunk.leaf_turn_id in valid_turn_ids
        ]

    def _populate_turn_character_states(
        self,
        conn: sqlite3.Connection,
        turns: list[TurnNodeRecord],
    ) -> list[TurnNodeRecord]:
        """Batch-load all character_states rows for the given turn nodes."""
        if not turns:
            return turns
        placeholders = ",".join("?" for _ in turns)
        cs_rows = conn.execute(
            f"SELECT * FROM character_states WHERE turn_id IN ({placeholders})",
            [t.id for t in turns],
        ).fetchall()
        states_by_turn: dict[str, dict[str, CharacterStateSnapshot]] = {}
        for r in cs_rows:
            tid = r["turn_id"]
            cid = r["character_id"]
            r_keys = r.keys()
            states_by_turn.setdefault(tid, {})[cid] = CharacterStateSnapshot(
                turn_id=tid,
                character_id=cid,
                current_location_id=r["current_location_id"],
                mood_label=r["mood_label"],
                valence=r["valence"],
                arousal=r["arousal"],
                active_want=r["active_want"],
                active_plan=r["active_plan"],
                relationship_notes=json.loads(r["relationship_notes_json"] or "{}"),
                equipped=json.loads(r["equipped_json"] or "[]")
                if "equipped_json" in r_keys
                else [],
                inventory=json.loads(r["inventory_json"] or "[]")
                if "inventory_json" in r_keys
                else [],
                unlocked_persona_keys=(
                    json.loads(r["unlocked_persona_keys_json"] or "[]")
                    if "unlocked_persona_keys_json" in r_keys
                    else []
                ),
                persona_knowledge_provenance=(
                    json.loads(r["persona_knowledge_provenance_json"] or "{}")
                    if "persona_knowledge_provenance_json" in r_keys
                    else {}
                ),
                care_state=_parse_care_state_json(
                    r["affective_state_json"]
                    if "affective_state_json" in r_keys
                    else None
                ),
                physical_stance=normalize_physical_stance(
                    r["physical_stance"] if "physical_stance" in r_keys else "unspecified"
                ),
                physical_context=sanitize_physical_context(
                    r["physical_context"] if "physical_context" in r_keys else ""
                ),
                arc_objective=_parse_arc_objective_json(
                    r["arc_objective_json"] if "arc_objective_json" in r_keys else None
                ),
                movement_plan=_parse_movement_plan_json(
                    r["movement_plan_json"] if "movement_plan_json" in r_keys else None
                ),
                join_meta=_parse_join_meta_json(
                    r["join_meta_json"] if "join_meta_json" in r_keys else None
                ),
            )
        for t in turns:
            t.character_states = states_by_turn.get(
                t.id,
                {t.character_state.character_id: t.character_state},
            )
        return turns

    def get_turn_node(self, turn_id: str) -> TurnNodeRecord:
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT
                    t.*,
                    ws.world_timestamp,
                    ws.active_location_id,
                    ws.scene_flags_json,
                    ws.campaign_elapsed_minutes,
                    ws.visited_location_ids_json,
                    ws.visited_container_ids_json,
                    ws.revealed_lore_ids_json,
                    ws.revealed_edge_ids_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    cs.character_id AS cs_character_id,
                    cs.current_location_id,
                    cs.mood_label,
                    cs.valence,
                    cs.arousal,
                    cs.active_want,
                    cs.active_plan,
                    cs.relationship_notes_json,
                    cs.equipped_json,
                    cs.inventory_json,
                    cs.unlocked_persona_keys_json,
                    cs.persona_knowledge_provenance_json,
                    cs.affective_state_json,
                    cs.physical_stance,
                    cs.physical_context,
                    cs.arc_objective_json,
                    cs.movement_plan_json,
                    cs.join_meta_json
                FROM turn_nodes t
                JOIN world_state_snapshots ws ON ws.turn_id = t.id
                JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
                    ELSE t.actor_id END
                )
                WHERE t.id = ?
                """,
                (turn_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Turn node '{turn_id}' not found")
            node = self._row_to_turn_node(row)
            return self._populate_turn_character_states(conn, [node])[0]
        finally:
            conn.close()

    def get_branch_turn_chain(
        self, leaf_turn_id: str, campaign_id: str | None = None
    ) -> list[TurnNodeRecord]:
        """Walk the conversation tree from root to leaf_turn_id using a recursive CTE."""
        conn = self._connect()
        try:
            anchor_clause = (
                "WHERE id = ? AND campaign_id = ?"
                if campaign_id is not None
                else "WHERE id = ?"
            )
            step_clause = (
                "AND t.campaign_id = ?"
                if campaign_id is not None
                else ""
            )
            params: tuple[str, ...] = (
                (leaf_turn_id, campaign_id, campaign_id)
                if campaign_id is not None
                else (leaf_turn_id,)
            )
            rows = conn.execute(
                f"""
                WITH RECURSIVE branch_path AS (
                    SELECT id, parent_turn_id, depth_index
                    FROM turn_nodes
                    {anchor_clause}
                    UNION ALL
                    SELECT t.id, t.parent_turn_id, t.depth_index
                    FROM turn_nodes t
                    JOIN branch_path bp ON t.id = bp.parent_turn_id
                    WHERE 1=1 {step_clause}
                )
                SELECT
                    t.*,
                    ws.world_timestamp,
                    ws.active_location_id,
                    ws.scene_flags_json,
                    ws.campaign_elapsed_minutes,
                    ws.visited_location_ids_json,
                    ws.visited_container_ids_json,
                    ws.revealed_lore_ids_json,
                    ws.revealed_edge_ids_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    cs.character_id AS cs_character_id,
                    cs.current_location_id,
                    cs.mood_label,
                    cs.valence,
                    cs.arousal,
                    cs.active_want,
                    cs.active_plan,
                    cs.relationship_notes_json,
                    cs.equipped_json,
                    cs.inventory_json,
                    cs.unlocked_persona_keys_json,
                    cs.persona_knowledge_provenance_json,
                    cs.affective_state_json,
                    cs.physical_stance,
                    cs.physical_context,
                    cs.arc_objective_json,
                    cs.movement_plan_json,
                    cs.join_meta_json
                FROM branch_path bp
                JOIN turn_nodes t ON t.id = bp.id
                JOIN world_state_snapshots ws ON ws.turn_id = t.id
                JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
                    ELSE t.actor_id END
                )
                ORDER BY t.depth_index ASC
                """,
                params,
            ).fetchall()
            turns = [self._row_to_turn_node(r) for r in rows]
            return self._populate_turn_character_states(conn, turns)
        finally:
            conn.close()

    def list_campaign_turn_nodes(self, campaign_id: str) -> list[TurnNodeRecord]:
        """Return all turn nodes across all branches for the Branch Tree visualizer."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    t.*,
                    ws.world_timestamp,
                    ws.active_location_id,
                    ws.scene_flags_json,
                    ws.campaign_elapsed_minutes,
                    ws.visited_location_ids_json,
                    ws.visited_container_ids_json,
                    ws.revealed_lore_ids_json,
                    ws.revealed_edge_ids_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    cs.character_id AS cs_character_id,
                    cs.current_location_id,
                    cs.mood_label,
                    cs.valence,
                    cs.arousal,
                    cs.active_want,
                    cs.active_plan,
                    cs.relationship_notes_json,
                    cs.equipped_json,
                    cs.inventory_json,
                    cs.unlocked_persona_keys_json,
                    cs.persona_knowledge_provenance_json,
                    cs.affective_state_json,
                    cs.physical_stance,
                    cs.physical_context,
                    cs.arc_objective_json,
                    cs.movement_plan_json,
                    cs.join_meta_json
                FROM turn_nodes t
                JOIN world_state_snapshots ws ON ws.turn_id = t.id
                JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
                    ELSE t.actor_id END
                )
                WHERE t.campaign_id = ?
                ORDER BY t.depth_index ASC, t.created_at ASC, t.rowid ASC
                """,
                (campaign_id,),
            ).fetchall()
            turns = [self._row_to_turn_node(r) for r in rows]
            return self._populate_turn_character_states(conn, turns)
        finally:
            conn.close()

    def delete_last_turn(
        self,
        campaign_id: str,
        turn_id: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Delete the active leaf turn (and its childless same-prompt swipes) without touching sibling or descendant branches."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        anchor_turn = leaf_turn
        if turn_id is not None and turn_id != leaf_turn.id:
            target_turn = self.get_turn_node(turn_id)
            if target_turn.campaign_id != campaign_id:
                raise ValueError(
                    f"Turn '{turn_id}' does not belong to campaign '{campaign_id}'"
                )
            if target_turn.parent_turn_id != leaf_turn.parent_turn_id:
                raise ValueError(
                    f"Turn '{turn_id}' is not the active last message turn of campaign '{campaign_id}'"
                )
            anchor_turn = target_turn

        if anchor_turn.parent_turn_id is None or anchor_turn.depth_index == 0:
            raise ValueError("Cannot delete the root opening scene turn")

        parent_id = anchor_turn.parent_turn_id
        conn = self._connect()
        try:
            has_descendants = conn.execute(
                "SELECT 1 FROM turn_nodes WHERE campaign_id = ? AND parent_turn_id = ? LIMIT 1",
                (campaign_id, anchor_turn.id),
            ).fetchone()
            if has_descendants is not None:
                raise ValueError("Cannot delete a turn that has descendant branches")

            rows = conn.execute(
                """
                SELECT t.id
                FROM turn_nodes t
                WHERE t.campaign_id = ?
                  AND (
                    t.id = ?
                    OR (
                      t.parent_turn_id = ?
                      AND t.user_message = ?
                      AND COALESCE(t.is_bookmarked, 0) = 0
                      AND NOT EXISTS (
                        SELECT 1
                        FROM turn_nodes child
                        WHERE child.campaign_id = ? AND child.parent_turn_id = t.id
                      )
                    )
                  )
                """,
                (
                    campaign_id,
                    anchor_turn.id,
                    parent_id,
                    anchor_turn.user_message,
                    campaign_id,
                ),
            ).fetchall()
            deleted_ids = [r["id"] for r in rows]
            if not deleted_ids:
                raise KeyError(f"No turns found to delete under parent '{parent_id}'")

            placeholders = ",".join("?" for _ in deleted_ids)

            # 0. Block deleting turns that anchor a closed chapter boundary
            chapter_hit = conn.execute(
                f"""
                SELECT id FROM campaign_chapters
                WHERE campaign_id = ?
                  AND (end_turn_id IN ({placeholders}) OR start_turn_id IN ({placeholders}))
                LIMIT 1
                """,
                [campaign_id, *deleted_ids, *deleted_ids],
            ).fetchone()
            if chapter_hit is not None:
                raise ChapterBoundaryConflictError(
                    "Cannot delete a turn that closes a chapter. Reopen or adjust the chapter first."
                )

            # 1. Roll back active_leaf_turn_id to parent_id if the active leaf is being deleted
            if leaf_turn.id in deleted_ids:
                conn.execute(
                    "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
                    (parent_id, campaign_id),
                )

            # 2. Delete vector entries, turn-anchored lore rows, and lore tombstones for deleted turns
            conn.execute(
                f"DELETE FROM vector_entries WHERE campaign_id = ? AND anchor_turn_id IN ({placeholders})",
                [campaign_id, *deleted_ids],
            )
            _prune_vector_superseded_turn_ids(conn, deleted_ids, campaign_id=campaign_id)
            deleted_set = set(deleted_ids)
            mem_rows = conn.execute(
                "SELECT character_id, memory_shards_json FROM campaign_character_memories WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchall()
            for mem_row in mem_rows:
                try:
                    raw_shards = json.loads(mem_row["memory_shards_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_shards, list):
                    continue
                kept_shards: list[Any] = []
                changed = False
                for shard in raw_shards:
                    if not isinstance(shard, dict):
                        continue
                    anchor = shard.get("anchor_turn_id")
                    if isinstance(anchor, str) and anchor in deleted_set:
                        changed = True
                        continue
                    shard_copy = dict(shard)
                    sup = shard_copy.get("superseded_at_turn_id")
                    if isinstance(sup, str) and sup in deleted_set:
                        shard_copy["superseded_at_turn_id"] = None
                        changed = True
                    sup_list = shard_copy.get("superseded_at_turn_ids")
                    if isinstance(sup_list, list):
                        filtered_sup = [tid for tid in sup_list if isinstance(tid, str) and tid not in deleted_set]
                        if len(filtered_sup) != len(sup_list):
                            shard_copy["superseded_at_turn_ids"] = filtered_sup
                            changed = True
                    kept_shards.append(shard_copy)
                if changed:
                    conn.execute(
                        "UPDATE campaign_character_memories SET memory_shards_json = ?, updated_at = ? WHERE campaign_id = ? AND character_id = ?",
                        (json.dumps(kept_shards), utc_now_iso(), campaign_id, mem_row["character_id"]),
                    )
            conn.execute(
                f"DELETE FROM lore_nodes WHERE campaign_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign_id, *deleted_ids],
            )
            conn.execute(
                f"DELETE FROM campaign_lore_tombstones WHERE campaign_id = ? AND turn_id IN ({placeholders})",
                [campaign_id, *deleted_ids],
            )

            # 3. Delete turn_nodes (cascades world_state_snapshots, character_states, episodic_chunks)
            conn.execute(
                f"DELETE FROM turn_nodes WHERE id IN ({placeholders})",
                deleted_ids,
            )

            # 4. Delete improvised spatial edges, locations, & containers created during the deleted turns, and restore superseded rows
            conn.execute(
                f"UPDATE location_edges SET superseded_at_turn_id = NULL WHERE world_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [campaign.world_id, *deleted_ids],
            )
            conn.execute(
                f"UPDATE location_nodes SET superseded_at_turn_id = NULL WHERE world_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [campaign.world_id, *deleted_ids],
            )
            conn.execute(
                f"DELETE FROM location_edges WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign.world_id, *deleted_ids],
            )
            conn.execute(
                f"DELETE FROM location_nodes WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign.world_id, *deleted_ids],
            )
            conn.execute(
                f"DELETE FROM location_containers WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign.world_id, *deleted_ids],
            )

            # 5. Clean up campaign_characters with no remaining character_states across the campaign
            conn.execute(
                """
                DELETE FROM campaign_characters
                WHERE campaign_id = ?
                  AND character_id != ?
                  AND NOT EXISTS (
                      SELECT 1 FROM character_states cs
                      JOIN turn_nodes t ON t.id = cs.turn_id
                      WHERE t.campaign_id = ? AND cs.character_id = campaign_characters.character_id
                  )
                """,
                [campaign_id, campaign.character_id, campaign_id],
            )

            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def checkout_turn_branch(
        self,
        campaign_id: str,
        turn_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Switch the campaign's active_leaf_turn_id to any node in the tree, rolling back state."""
        self.get_campaign(campaign_id, owner_id=owner_id)
        turn = self.get_turn_node(turn_id)
        if turn.campaign_id != campaign_id:
            raise ValueError(f"Turn '{turn_id}' does not belong to campaign '{campaign_id}'")
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
                (turn_id, campaign_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def _build_active_branch_state_fields(
        self,
        campaign: CampaignRecord,
        branch_turns: list[TurnNodeRecord],
    ) -> dict[str, Any]:
        """Assemble branch-scoped live world, location, character, and chunk fields."""
        campaign_id = campaign.id
        valid_turn_ids = {t.id for t in branch_turns}
        leaf_turn = branch_turns[-1]

        world_filtered = self.get_world(
            campaign.world_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=campaign_id,
        )
        visited_set = set(leaf_turn.world_snapshot.visited_location_ids or []) | {
            leaf_turn.world_snapshot.active_location_id
        }
        loc_by_id = {loc.id: loc for loc in world_filtered.locations}
        for loc in world_filtered.locations:
            loc.is_visited = loc.id in visited_set

        active_loc = self.get_location(
            leaf_turn.world_snapshot.active_location_id,
            campaign_id=campaign_id,
            valid_turn_ids=valid_turn_ids,
        )
        if active_loc.id in loc_by_id:
            ov_active = loc_by_id[active_loc.id]
            active_loc = ov_active.model_copy(
                update={"lore_nodes": active_loc.lore_nodes, "is_visited": True}
            )
        else:
            active_loc.is_visited = True

        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id,
            leaf_turn.world_snapshot.revealed_edge_ids,
        )
        gm_lore_unlocked = bool(campaign.world_settings.unlock_lore)

        neighbors = self.get_neighbor_locations(
            campaign.world_id,
            active_loc.id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=campaign_id,
        )
        neighbors = [
            nb
            for nb in neighbors
            if not nb.is_secret
            or is_edge_revealed(
                nb.edge_id,
                active_loc.id,
                nb.destination.id,
                revealed_ids,
                revealed_pairs,
            )
        ]
        for nb in neighbors:
            if nb.destination.id in loc_by_id:
                ov_dest = loc_by_id[nb.destination.id]
                nb.destination = ov_dest.model_copy(
                    update={"lore_nodes": nb.destination.lore_nodes}
                )
            else:
                nb.destination.is_visited = nb.destination.id in visited_set

        visible_edges = [
            edge
            for edge in world_filtered.edges
            if gm_lore_unlocked
            or not edge.is_secret
            or is_edge_revealed(
                edge.id,
                edge.from_location_id,
                edge.to_location_id,
                revealed_ids,
                revealed_pairs,
            )
        ]
        all_episodic_chunks = self.list_campaign_episodic_chunks(campaign_id)
        episodic_chunks = [
            chunk
            for chunk in all_episodic_chunks
            if chunk.leaf_turn_id in valid_turn_ids
        ]

        in_transit_ids = get_in_transit_character_ids(
            leaf_turn.world_snapshot.parties,
            leaf_turn.character_states,
        )
        present_ids = [
            cid
            for cid, st in leaf_turn.character_states.items()
            if st.current_location_id == active_loc.id and cid not in in_transit_ids
        ]

        char_ids: list[str] = []
        if leaf_turn.character_states:
            if campaign.character_id and campaign.character_id in leaf_turn.character_states:
                char_ids.append(campaign.character_id)
            for cid in leaf_turn.character_states.keys():
                if cid not in char_ids:
                    char_ids.append(cid)
        elif campaign.character_id:
            char_ids.append(campaign.character_id)

        char_records: dict[str, CharacterRecord] = {}
        for cid in char_ids:
            try:
                char_records[cid] = self.get_character(
                    cid, campaign_id=campaign_id, valid_turn_ids=valid_turn_ids
                )
            except KeyError:
                pass

        persona_turn_state = self.get_campaign_persona_turn_state(
            leaf_turn.id, campaign_id=campaign_id
        )
        if persona_turn_state is None:
            persona_snap = campaign.persona_snapshot
            persona_turn_state = PersonaTurnStateSnapshot(
                turn_id=leaf_turn.id,
                equipped=list(persona_snap.equipped) if persona_snap is not None else [],
                inventory=list(persona_snap.inventory) if persona_snap is not None else [],
                physical_stance="unspecified",
                physical_context="",
            )

        leaf_snap = leaf_turn.world_snapshot
        world_filtered.locations = [
            loc.model_copy(
                update={
                    "props": resolve_effective_location_props(
                        loc,
                        leaf_snap,
                        include_hidden=gm_lore_unlocked,
                        preserve_hidden_flag=True,
                    )
                }
            )
            for loc in world_filtered.locations
        ]
        active_loc = active_loc.model_copy(
            update={
                "props": resolve_effective_location_props(
                    active_loc,
                    leaf_snap,
                    include_hidden=gm_lore_unlocked,
                    preserve_hidden_flag=True,
                )
            }
        )
        for nb in neighbors:
            nb.destination = nb.destination.model_copy(
                update={
                    "props": resolve_effective_location_props(
                        nb.destination,
                        leaf_snap,
                        include_hidden=gm_lore_unlocked,
                        preserve_hidden_flag=True,
                    )
                }
            )

        return {
            "campaign": campaign,
            "current_world_snapshot": leaf_turn.world_snapshot,
            "current_character_state": leaf_turn.character_state,
            "current_persona_turn_state": persona_turn_state,
            "character_states": leaf_turn.character_states,
            "character_records": char_records,
            "present_character_ids": present_ids,
            "active_location": active_loc,
            "neighbor_locations": neighbors,
            "visible_locations": world_filtered.locations,
            "visible_edges": visible_edges,
            "containers": world_filtered.containers,
            "world_lore_nodes": world_filtered.lore_nodes,
            "episodic_chunks": episodic_chunks,
            "all_episodic_chunks": all_episodic_chunks,
            "chapters": self.list_campaign_chapters_for_branch(campaign_id, branch_turns),
        }

    @staticmethod
    def _filter_turns_hidden_spawned_props(
        turns: list[TurnNodeRecord],
        leaf_snap: WorldStateSnapshot,
        *,
        gm_lore_unlocked: bool,
    ) -> None:
        if gm_lore_unlocked:
            return
        rev_props_set = set(leaf_snap.revealed_prop_ids or [])
        seen_turns: set[int] = set()
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            t_rev = set(t.world_snapshot.revealed_prop_ids or []) | rev_props_set
            t.world_snapshot = t.world_snapshot.model_copy(
                update={
                    "spawned_props": [
                        sp
                        for sp in (t.world_snapshot.spawned_props or [])
                        if not sp.is_hidden or sp.id in t_rev
                    ]
                }
            )

    @staticmethod
    def _filter_turns_secret_movement_state(
        turns: list[TurnNodeRecord],
        edges: list[LocationEdge],
        revealed_ids: set[str],
        revealed_pairs: set[tuple[str, str]],
        *,
        gm_lore_unlocked: bool,
        non_secret_reachable_ids: set[str] | None = None,
    ) -> None:
        if gm_lore_unlocked:
            return
        seen_turns: set[int] = set()
        t_rev_ids = set(revealed_ids)
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            if t.world_snapshot.parties:
                t.world_snapshot = t.world_snapshot.model_copy(
                    update={
                        "parties": [
                            p.model_copy(
                                update={
                                    "movement_plan": mask_movement_plan_for_player(
                                        p.movement_plan,
                                        edges=edges,
                                        revealed_edge_ids=t_rev_ids,
                                        revealed_edge_pairs=revealed_pairs,
                                        non_secret_reachable_ids=non_secret_reachable_ids,
                                    )
                                }
                            )
                            if p.movement_plan is not None
                            else p
                            for p in t.world_snapshot.parties
                        ]
                    }
                )
            if t.character_state.movement_plan is not None:
                t.character_state = t.character_state.model_copy(
                    update={
                        "movement_plan": mask_movement_plan_for_player(
                            t.character_state.movement_plan,
                            edges=edges,
                            revealed_edge_ids=t_rev_ids,
                            revealed_edge_pairs=revealed_pairs,
                            non_secret_reachable_ids=non_secret_reachable_ids,
                        )
                    }
                )
            if t.character_states:
                masked_states: dict[str, CharacterStateSnapshot] = {}
                changed_cs = False
                for cid, st in t.character_states.items():
                    if st.movement_plan is not None:
                        changed_cs = True
                        masked_states[cid] = st.model_copy(
                            update={
                                "movement_plan": mask_movement_plan_for_player(
                                    st.movement_plan,
                                    edges=edges,
                                    revealed_edge_ids=t_rev_ids,
                                    revealed_edge_pairs=revealed_pairs,
                                    non_secret_reachable_ids=non_secret_reachable_ids,
                                )
                            }
                        )
                    else:
                        masked_states[cid] = st
                if changed_cs:
                    t.character_states = masked_states
            if t.post_turn and t.post_turn.party_event_delta and t.post_turn.party_event_delta.movement_events:
                masked_evs = mask_movement_events_for_player(
                    t.post_turn.party_event_delta.movement_events,
                    edges=edges,
                    revealed_edge_ids=t_rev_ids,
                    revealed_edge_pairs=revealed_pairs,
                    non_secret_reachable_ids=non_secret_reachable_ids,
                )
                t.post_turn = t.post_turn.model_copy(
                    update={
                        "party_event_delta": t.post_turn.party_event_delta.model_copy(
                            update={"movement_events": masked_evs}
                        )
                    }
                )

    def _mask_secret_movement_for_branch(
        self,
        campaign: CampaignRecord,
        branch_turns: list[TurnNodeRecord],
        turns_to_mask: list[TurnNodeRecord],
    ) -> None:
        if campaign.world_settings.unlock_lore or not branch_turns:
            return
        leaf_turn = branch_turns[-1]
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=campaign.id,
        )
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id,
            leaf_turn.world_snapshot.revealed_edge_ids,
        )
        start_loc_id = next(
            (loc.id for loc in world.locations if loc.is_starting_location),
            world.locations[0].id if world.locations else leaf_turn.world_snapshot.active_location_id,
        )
        non_secret_reachable_ids = compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=leaf_turn.world_snapshot.visited_location_ids or (),
            current_location_id=leaf_turn.world_snapshot.active_location_id,
        )
        self._filter_turns_secret_movement_state(
            turns_to_mask,
            world.edges,
            revealed_ids,
            revealed_pairs,
            gm_lore_unlocked=False,
            non_secret_reachable_ids=non_secret_reachable_ids,
        )

    def mask_turn_node_for_player(
        self,
        campaign: CampaignRecord,
        turn: TurnNodeRecord,
        *,
        branch_turns: list[TurnNodeRecord] | None = None,
    ) -> TurnNodeRecord:
        """Return a Player-Mode masked copy of a single TurnNodeRecord without mutating the input."""
        if campaign.world_settings.unlock_lore:
            return turn
        eff_branch = branch_turns or (
            self.get_branch_turn_chain(campaign.active_leaf_turn_id)
            if campaign.active_leaf_turn_id
            else [turn]
        )
        leaf_snap = eff_branch[-1].world_snapshot if eff_branch else turn.world_snapshot
        masked_copy = turn.model_copy(deep=True)
        self._filter_turns_hidden_spawned_props(
            [masked_copy],
            leaf_snap,
            gm_lore_unlocked=False,
        )
        self._mask_secret_movement_for_branch(
            campaign,
            eff_branch,
            [masked_copy],
        )
        return masked_copy

    def get_campaign_state_bundle(
        self,
        campaign_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Assemble the full live state bundle for the active branch."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no root turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        all_turns = self.list_campaign_turn_nodes(campaign_id)
        self._filter_deleted_turn_media([*branch_turns, *all_turns])
        leaf_turn = branch_turns[-1]
        self._filter_turns_hidden_spawned_props(
            [*branch_turns, *all_turns],
            leaf_turn.world_snapshot,
            gm_lore_unlocked=bool(campaign.world_settings.unlock_lore),
        )
        self._mask_secret_movement_for_branch(
            campaign,
            branch_turns,
            [*branch_turns, *all_turns],
        )
        fields = self._build_active_branch_state_fields(campaign, branch_turns)
        return CampaignStateBundle(
            active_branch_turns=branch_turns,
            all_turn_nodes=all_turns,
            **fields,
        )

    def get_campaign_turn_delta(
        self,
        campaign_id: str,
        owner_id: str | None = None,
    ) -> CampaignTurnDelta:
        """Assemble the slim O(1) incremental post-turn state delta without O(N) turn arrays."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no root turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        leaf_turn = branch_turns[-1]
        self._filter_deleted_turn_media([leaf_turn])
        self._filter_turns_hidden_spawned_props(
            [leaf_turn],
            leaf_turn.world_snapshot,
            gm_lore_unlocked=bool(campaign.world_settings.unlock_lore),
        )
        self._mask_secret_movement_for_branch(
            campaign,
            branch_turns,
            [leaf_turn],
        )
        fields = self._build_active_branch_state_fields(campaign, branch_turns)
        return CampaignTurnDelta(
            turn=leaf_turn,
            **fields,
        )

    def _filter_deleted_turn_media(self, turns: list[TurnNodeRecord]) -> None:
        """Strip first_visit_media items whose media_assets row or file no longer exists, and hydrate linked videos."""
        referenced_ids: set[str] = set()
        for t in turns:
            if t.post_turn and t.post_turn.first_visit_media:
                for item in t.post_turn.first_visit_media:
                    if item.media_id:
                        referenced_ids.add(item.media_id)
        if not referenced_ids:
            return

        placeholders = ",".join("?" for _ in referenced_ids)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM media_assets WHERE id IN ({placeholders})",
                list(referenced_ids),
            ).fetchall()
            valid_assets = {
                str(r["id"]): dict(r)
                for r in rows
                if self._asset_file_exists(r)
            }
            videos_by_parent = self.get_linked_videos_map(conn, list(valid_assets.keys()))
        finally:
            conn.close()

        seen_turns: set[int] = set()
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            if t.post_turn and t.post_turn.first_visit_media:
                updated_items = []
                for item in t.post_turn.first_visit_media:
                    asset = valid_assets.get(item.media_id)
                    if asset is None:
                        continue
                    vid = videos_by_parent.get(item.media_id)
                    updated_items.append(
                        item.model_copy(
                            update={
                                "image_url": self.build_public_or_asset_url(asset),
                                "video_url": f"/api/media/assets/{vid['id']}" if vid else None,
                                "video_mime_type": vid["mime_type"] if vid else None,
                            }
                        )
                    )
                t.post_turn.first_visit_media = updated_items

    def update_turn_telemetry(self, turn_id: str, telemetry: TurnTelemetry) -> None:
        """Persist finalized per-turn context telemetry onto an existing turn node."""
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
                (telemetry.model_dump_json(), turn_id),
            )
            conn.commit()
        finally:
            conn.close()

    def restore_turn_canonical_states(
        self,
        *,
        turn_id: str,
        character_states: list[CharacterStateSnapshot],
        telemetry: TurnTelemetry | None = None,
    ) -> None:
        """Restore canonical non-provisional character states if Phase 5 Clerk fails."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            exists = conn.execute(
                "SELECT 1 FROM turn_nodes WHERE id = ?",
                (turn_id,),
            ).fetchone()
            if not exists:
                conn.rollback()
                return
            for st in character_states:
                conn.execute(
                    """
                    UPDATE character_states
                    SET mood_label = ?,
                        valence = ?,
                        arousal = ?,
                        active_want = ?,
                        active_plan = ?,
                        affective_state_json = ?,
                        physical_stance = ?,
                        physical_context = ?,
                        arc_objective_json = ?,
                        movement_plan_json = ?,
                        join_meta_json = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (
                        st.mood_label,
                        st.valence,
                        st.arousal,
                        st.active_want,
                        st.active_plan,
                        _dump_care_state_json(st.care_state),
                        normalize_physical_stance(st.physical_stance),
                        sanitize_physical_context(st.physical_context),
                        _dump_arc_objective_json(st.arc_objective),
                        _dump_movement_plan_json(st.movement_plan),
                        _dump_join_meta_json(st.join_meta),
                        turn_id,
                        st.character_id,
                    ),
                )
            if telemetry is not None:
                conn.execute(
                    "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
                    (telemetry.model_dump_json(), turn_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_turn_bookmark(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        is_bookmarked: bool | Any = UNSET,
        user_note: str | None | Any = UNSET,
        owner_id: str | None = None,
    ) -> TurnNodeRecord:
        """Toggle turn bookmark state and/or update personal note without modifying post_turn_json."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        turn = self.get_turn_node(turn_id)
        if turn.campaign_id != campaign_id:
            raise KeyError(
                f"Turn node '{turn_id}' not found in campaign '{campaign_id}'"
            )
        if turn.depth_index == 0:
            raise ValueError("Turn #0 cannot be bookmarked.")
        if turn.actor_id == "__arrival__":
            raise ValueError("Map-move turns cannot be bookmarked.")

        updates: list[str] = []
        params: list[Any] = []
        if is_bookmarked is not UNSET:
            updates.append("is_bookmarked = ?")
            params.append(1 if bool(is_bookmarked) else 0)
        if user_note is not UNSET:
            if user_note is None:
                cleaned_note: str | None = None
            else:
                normalized = " ".join(
                    str(user_note).replace("\r", " ").replace("\n", " ").split()
                ).strip()
                cleaned_note = normalized[:500] if normalized else None
            updates.append("user_note = ?")
            params.append(cleaned_note)

        if updates:
            conn = self._connect()
            try:
                conn.execute(
                    f"UPDATE turn_nodes SET {', '.join(updates)} WHERE id = ? AND campaign_id = ?",
                    [*params, turn_id, campaign_id],
                )
                conn.commit()
            finally:
                conn.close()

        return self.mask_turn_node_for_player(campaign, self.get_turn_node(turn_id))

    @staticmethod
    def _row_to_turn_node(r: sqlite3.Row) -> TurnNodeRecord:
        post_json = r["post_turn_json"]
        base_cog = CognitionBlock.model_validate_json(r["cognition_json"])
        cognitions_map: dict[str, CognitionBlock] = {}
        cognition_names: dict[str, str] = {}
        if "cognitions_json" in r.keys() and r["cognitions_json"]:
            try:
                parsed_cogs = json.loads(r["cognitions_json"])
                if isinstance(parsed_cogs, dict) and "cognitions" in parsed_cogs:
                    cognitions_map = {
                        cid: CognitionBlock.model_validate(cdata)
                        for cid, cdata in parsed_cogs["cognitions"].items()
                    }
                    cognition_names = dict(parsed_cogs.get("character_names") or {})
                elif isinstance(parsed_cogs, dict):
                    cognitions_map = {
                        cid: CognitionBlock.model_validate(cdata)
                        for cid, cdata in parsed_cogs.items()
                    }
            except Exception:
                pass
        if not cognitions_map and r["actor_id"] not in ("__narrator__", "__arrival__", "__solo__") and not base_cog.skipped:
            cognitions_map = {r["actor_id"]: base_cog}

        whispers_list: list[CharacterWhisper] = []
        if "whispers_json" in r.keys() and r["whispers_json"]:
            try:
                whispers_list = [
                    CharacterWhisper.model_validate(w)
                    for w in json.loads(r["whispers_json"])
                ]
            except Exception:
                pass

        parties_list: list[PartyRecord] = []
        if "parties_json" in r.keys() and r["parties_json"]:
            try:
                parties_list = [
                    PartyRecord.model_validate(p)
                    for p in json.loads(r["parties_json"])
                ]
            except Exception:
                pass

        telemetry_obj: TurnTelemetry | None = None
        if "telemetry_json" in r.keys() and r["telemetry_json"]:
            try:
                telemetry_obj = TurnTelemetry.model_validate_json(r["telemetry_json"])
            except Exception:
                telemetry_obj = None

        routing_obj: TurnRoutingDecision | None = None
        if "routing_json" in r.keys() and r["routing_json"]:
            try:
                routing_obj = TurnRoutingDecision.model_validate_json(r["routing_json"])
            except Exception:
                routing_obj = None

        spawned_props_list: list[SpawnedLocationProp] = []
        if "spawned_props_json" in r.keys() and r["spawned_props_json"]:
            try:
                spawned_props_list = [
                    SpawnedLocationProp.model_validate(sp)
                    for sp in json.loads(r["spawned_props_json"] or "[]")
                ]
            except Exception:
                pass

        search_depths_map: dict[str, int] = {}
        if (
            "location_search_last_turn_depth_json" in r.keys()
            and r["location_search_last_turn_depth_json"]
        ):
            try:
                raw_sd = json.loads(r["location_search_last_turn_depth_json"] or "{}")
                if isinstance(raw_sd, dict):
                    search_depths_map = {str(k): int(v) for k, v in raw_sd.items()}
            except Exception:
                pass

        return TurnNodeRecord(
            id=r["id"],
            campaign_id=r["campaign_id"],
            parent_turn_id=r["parent_turn_id"],
            depth_index=r["depth_index"],
            user_message=r["user_message"],
            actor_id=r["actor_id"],
            raw_prose=r["raw_prose"],
            cognition=base_cog,
            cognitions=cognitions_map,
            cognition_character_names=cognition_names,
            whispers=whispers_list,
            pre_turn=PreTurnAnalysis.model_validate_json(r["pre_turn_json"]),
            post_turn=PostTurnStateDelta.model_validate_json(post_json) if post_json else None,
            world_snapshot=WorldStateSnapshot(
                turn_id=r["id"],
                world_timestamp=r["world_timestamp"],
                active_location_id=r["active_location_id"],
                scene_flags=json.loads(r["scene_flags_json"] or "[]"),
                campaign_elapsed_minutes=(
                    int(r["campaign_elapsed_minutes"] or 0)
                    if "campaign_elapsed_minutes" in r.keys()
                    else 0
                ),
                visited_location_ids=(
                    json.loads(r["visited_location_ids_json"] or "[]")
                    if "visited_location_ids_json" in r.keys()
                    else []
                ),
                visited_container_ids=(
                    json.loads(r["visited_container_ids_json"] or "[]")
                    if "visited_container_ids_json" in r.keys()
                    else []
                ),
                revealed_lore_ids=(
                    json.loads(r["revealed_lore_ids_json"] or "[]")
                    if "revealed_lore_ids_json" in r.keys()
                    else []
                ),
                revealed_edge_ids=(
                    json.loads(r["revealed_edge_ids_json"] or "[]")
                    if "revealed_edge_ids_json" in r.keys()
                    else []
                ),
                revealed_prop_ids=(
                    json.loads(r["revealed_prop_ids_json"] or "[]")
                    if "revealed_prop_ids_json" in r.keys()
                    else []
                ),
                claimed_prop_ids=(
                    json.loads(r["claimed_prop_ids_json"] or "[]")
                    if "claimed_prop_ids_json" in r.keys()
                    else []
                ),
                spawned_props=spawned_props_list,
                location_search_last_turn_depth=search_depths_map,
                auto_spawned_prop_location_ids=(
                    json.loads(r["auto_spawned_prop_location_ids_json"] or "[]")
                    if "auto_spawned_prop_location_ids_json" in r.keys()
                    else []
                ),
                parties=parties_list,
            ),
            character_state=CharacterStateSnapshot(
                turn_id=r["id"],
                character_id=r["cs_character_id"],
                current_location_id=r["current_location_id"],
                mood_label=r["mood_label"],
                valence=r["valence"],
                arousal=r["arousal"],
                active_want=r["active_want"],
                active_plan=r["active_plan"],
                relationship_notes=json.loads(r["relationship_notes_json"] or "{}"),
                equipped=json.loads(r["equipped_json"] or "[]")
                if "equipped_json" in r.keys()
                else [],
                inventory=json.loads(r["inventory_json"] or "[]")
                if "inventory_json" in r.keys()
                else [],
                unlocked_persona_keys=(
                    json.loads(r["unlocked_persona_keys_json"] or "[]")
                    if "unlocked_persona_keys_json" in r.keys()
                    else []
                ),
                persona_knowledge_provenance=(
                    json.loads(r["persona_knowledge_provenance_json"] or "{}")
                    if "persona_knowledge_provenance_json" in r.keys()
                    else {}
                ),
                care_state=_parse_care_state_json(
                    r["affective_state_json"]
                    if "affective_state_json" in r.keys()
                    else None
                ),
                physical_stance=normalize_physical_stance(
                    r["physical_stance"] if "physical_stance" in r.keys() else "unspecified"
                ),
                physical_context=sanitize_physical_context(
                    r["physical_context"] if "physical_context" in r.keys() else ""
                ),
                arc_objective=_parse_arc_objective_json(
                    r["arc_objective_json"] if "arc_objective_json" in r.keys() else None
                ),
                movement_plan=_parse_movement_plan_json(
                    r["movement_plan_json"] if "movement_plan_json" in r.keys() else None
                ),
                join_meta=_parse_join_meta_json(
                    r["join_meta_json"] if "join_meta_json" in r.keys() else None
                ),
            ),
            recalled_items=[
                RecalledMemoryItem.model_validate(item)
                for item in json.loads(r["recalled_items_json"] or "[]")
            ],
            telemetry=telemetry_obj,
            routing=routing_obj,
            is_bookmarked=(
                bool(r["is_bookmarked"])
                if "is_bookmarked" in r.keys() and r["is_bookmarked"]
                else False
            ),
            user_note=(
                r["user_note"]
                if "user_note" in r.keys() and r["user_note"]
                else None
            ),
            created_at=r["created_at"],
        )
