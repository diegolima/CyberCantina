"""Location prop resolution and turn/character snapshot hydration."""

from __future__ import annotations

from collections.abc import Sequence
import json
import sqlite3
from typing import Any

from app.db.repos.base import (
    UNSET,
    _parse_arc_objective_json,
    _parse_care_state_json,
    _parse_join_meta_json,
    _parse_movement_plan_json,
)
from app.db.repos.fog_of_war import (
    resolve_effective_bypass_blocked_links,
    resolve_legacy_disclosures,
    resolve_legacy_discovered_state,
)
from app.errors import DomainBadRequestError
from app.schemas.actor_identity import (
    is_legacy_player_sentinel,
    resolve_legacy_actor_key_map,
    resolve_legacy_party_record,
)
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.party import PartyRecord
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.spatial_links import coerce_edge_block_overrides
from app.schemas.routing import TurnRoutingDecision
from app.schemas.telemetry import TurnTelemetry
from app.schemas.turn import (
    CharacterWhisper,
    NON_CHARACTER_ACTORS,
    PostTurnStateDelta,
    PreTurnAnalysis,
    RecalledMemoryItem,
    SYNTHETIC_WAYPOINT_ACTORS,
    SpawnedLocationProp,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNode, LocationProp


def _remap_legacy_care_relations(
    care_state: Any,
    persona_character_id: str | None,
) -> Any:
    """Remap legacy 'user'/'player' CARE relation keys to persona_character_id on read."""
    clean_persona = (persona_character_id or "").strip()
    if care_state is None or not clean_persona or not getattr(care_state, "relations", None):
        return care_state
    if not any(is_legacy_player_sentinel(k) for k in care_state.relations):
        return care_state
    next_relations: dict[str, Any] = {}
    for raw_key, rel in care_state.relations.items():
        eff_key = clean_persona if is_legacy_player_sentinel(raw_key) else raw_key
        eff_rel = (
            rel.model_copy(update={"target_id": eff_key})
            if getattr(rel, "target_id", eff_key) != eff_key
            else rel
        )
        if eff_key not in next_relations or not is_legacy_player_sentinel(raw_key):
            next_relations[eff_key] = eff_rel
    return care_state.model_copy(update={"relations": next_relations})


def _row_to_character_snapshot(
    pcs: sqlite3.Row,
    *,
    turn_id: str,
    character_id: str,
    clear_pending_arrival_cue: bool = False,
    persona_character_id: str | None = None,
    world_snapshot: WorldStateSnapshot | None = None,
    legacy_persona_bypass_json: str | None = None,
    is_active_pov: bool = False,
) -> CharacterStateSnapshot:
    """Hydrate a CharacterStateSnapshot from a character_states SQLite row with legacy fallbacks."""
    pcs_keys = pcs.keys()
    raw_join = _parse_join_meta_json(pcs["join_meta_json"] if "join_meta_json" in pcs_keys else None)
    if clear_pending_arrival_cue and raw_join is not None:
        raw_join = raw_join.without_pending_arrival_cue()
    raw_unlocked = (
        pcs["unlocked_persona_keys_json"]
        if "unlocked_persona_keys_json" in pcs_keys
        else None
    )
    raw_prov = (
        pcs["persona_knowledge_provenance_json"]
        if "persona_knowledge_provenance_json" in pcs_keys
        else None
    )
    actor_disclosures, actor_disclosure_prov = resolve_legacy_disclosures(
        raw_actor_disclosures_json=(
            pcs["actor_disclosures_json"]
            if "actor_disclosures_json" in pcs_keys
            else None
        ),
        raw_actor_disclosure_provenance_json=(
            pcs["actor_disclosure_provenance_json"]
            if "actor_disclosure_provenance_json" in pcs_keys
            else None
        ),
        raw_unlocked_persona_keys_json=raw_unlocked,
        raw_persona_knowledge_provenance_json=raw_prov,
        persona_character_id=persona_character_id,
    )
    discovered_state = resolve_legacy_discovered_state(
        pcs["discovered_state_json"] if "discovered_state_json" in pcs_keys else None,
        world_snapshot=world_snapshot,
        current_location_id=pcs["current_location_id"],
        is_active_pov=is_active_pov,
    )
    bypass_links = resolve_effective_bypass_blocked_links(
        raw_state_bypass_json=(
            pcs["bypass_blocked_links_json"]
            if "bypass_blocked_links_json" in pcs_keys
            else None
        ),
        raw_legacy_persona_bypass_json=legacy_persona_bypass_json,
    )
    raw_rel_notes = json.loads(pcs["relationship_notes_json"] or "{}")
    rel_notes = (
        resolve_legacy_actor_key_map(raw_rel_notes, persona_character_id)
        if persona_character_id
        else raw_rel_notes
    )
    care_state = _remap_legacy_care_relations(
        _parse_care_state_json(
            pcs["affective_state_json"] if "affective_state_json" in pcs_keys else None
        ),
        persona_character_id,
    )
    raw_stance = (
        pcs["autonomy_stance"]
        if "autonomy_stance" in pcs_keys and pcs["autonomy_stance"] in ("autonomous", "cautious")
        else "autonomous"
    )
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=character_id,
        current_location_id=pcs["current_location_id"],
        mood_label=pcs["mood_label"],
        valence=pcs["valence"],
        arousal=pcs["arousal"],
        active_want=pcs["active_want"],
        active_plan=pcs["active_plan"],
        relationship_notes=rel_notes,
        equipped=json.loads(pcs["equipped_json"] or "[]") if "equipped_json" in pcs_keys else [],
        inventory=json.loads(pcs["inventory_json"] or "[]") if "inventory_json" in pcs_keys else [],
        unlocked_persona_keys=(
            json.loads(raw_unlocked or "[]") if raw_unlocked else []
        ),
        persona_knowledge_provenance=(
            json.loads(raw_prov or "{}") if raw_prov else {}
        ),
        bypass_blocked_links=bypass_links,
        discovered_state=discovered_state,
        actor_disclosures=actor_disclosures,
        actor_disclosure_provenance=actor_disclosure_prov,
        care_state=care_state,
        physical_stance=normalize_physical_stance(
            pcs["physical_stance"] if "physical_stance" in pcs_keys else "unspecified"
        ),
        physical_context=sanitize_physical_context(
            pcs["physical_context"] if "physical_context" in pcs_keys else ""
        ),
        autonomy_stance=raw_stance,
        handover_seeded_at_turn_id=(
            pcs["handover_seeded_at_turn_id"]
            if "handover_seeded_at_turn_id" in pcs_keys and pcs["handover_seeded_at_turn_id"]
            else None
        ),
        paused_transit_from_location_id=(
            pcs["paused_transit_from_location_id"]
            if "paused_transit_from_location_id" in pcs_keys and pcs["paused_transit_from_location_id"]
            else None
        ),
        arc_objective=_parse_arc_objective_json(pcs["arc_objective_json"] if "arc_objective_json" in pcs_keys else None),
        movement_plan=_parse_movement_plan_json(pcs["movement_plan_json"] if "movement_plan_json" in pcs_keys else None),
        join_meta=raw_join,
    )


def resolve_effective_location_props(
    location: LocationNode,
    world_snapshot: WorldStateSnapshot | None,
    *,
    include_hidden: bool = True,
    preserve_hidden_flag: bool = False,
    revealed_prop_ids_override: Sequence[str] | None = None,
) -> list[LocationProp]:
    """Resolve unclaimed effective LocationProps for a Level 0 location against a branch snapshot."""
    base_props = list(getattr(location, "props", None) or [])
    if world_snapshot is None:
        return [p for p in base_props if include_hidden or not p.is_hidden]

    claimed_set = set(world_snapshot.claimed_prop_ids or [])
    revealed_set = (
        set(revealed_prop_ids_override)
        if revealed_prop_ids_override is not None
        else set(world_snapshot.revealed_prop_ids or [])
    )
    spawned_by_id: dict[str, LocationProp] = {}
    for sp in world_snapshot.spawned_props or []:
        if sp.location_id == location.id:
            spawned_by_id[sp.id] = LocationProp(
                id=sp.id,
                name=sp.name,
                note=sp.note,
                directives=getattr(sp, "directives", "") or "",
                flags=list(sp.flags),
                lore_id=sp.lore_id,
                is_hidden=sp.is_hidden,
                auto_spawned=sp.auto_spawned,
                unlocks_links=[
                    ov.model_copy() for ov in (getattr(sp, "unlocks_links", None) or ())
                ],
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


class TurnsHydrationMixin:
    """Turn node and branch chain hydration queries and bookmark/telemetry updates."""

    def _populate_turn_character_states(
        self,
        conn: sqlite3.Connection,
        turns: list[TurnNodeRecord],
    ) -> list[TurnNodeRecord]:
        """Batch-load all character_states rows for the given turn nodes."""
        if not turns:
            return turns
        turn_ids = [t.id for t in turns]
        turn_by_id = {t.id: t for t in turns}
        campaign_id = turns[0].campaign_id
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
        camp_active_pov = (
            str(camp_row["active_pov_actor_id"]).strip() or None
            if camp_row and "active_pov_actor_id" in camp_keys and camp_row["active_pov_actor_id"]
            else None
        )
        placeholders = ",".join("?" for _ in turns)
        pts_bypass_by_turn: dict[str, str | None] = {}
        for pr in conn.execute(
            f"SELECT turn_id, player_bypass_blocked_links_json FROM persona_turn_states WHERE turn_id IN ({placeholders})",
            turn_ids,
        ).fetchall():
            pts_keys = pr.keys()
            pts_bypass_by_turn[pr["turn_id"]] = (
                pr["player_bypass_blocked_links_json"]
                if "player_bypass_blocked_links_json" in pts_keys
                else None
            )
        cs_rows = conn.execute(
            f"""
            SELECT *
            FROM character_states
            WHERE turn_id IN ({placeholders})
            ORDER BY CASE WHEN character_id = ? THEN 1 ELSE 0 END, rowid ASC
            """,
            [*turn_ids, persona_char_id or ""],
        ).fetchall()
        states_by_turn: dict[str, dict[str, CharacterStateSnapshot]] = {}
        for r in cs_rows:
            tid = r["turn_id"]
            cid = r["character_id"]
            t_node = turn_by_id.get(tid)
            turn_pov_id = (
                (t_node.pov_actor_id if t_node else None)
                or camp_active_pov
                or persona_char_id
            )
            states_by_turn.setdefault(tid, {})[cid] = _row_to_character_snapshot(
                r,
                turn_id=tid,
                character_id=cid,
                persona_character_id=persona_char_id,
                world_snapshot=t_node.world_snapshot if t_node else None,
                legacy_persona_bypass_json=(
                    pts_bypass_by_turn.get(tid)
                    if persona_char_id and cid == persona_char_id
                    else None
                ),
                is_active_pov=bool(turn_pov_id and cid == turn_pov_id),
            )
        for t in turns:
            if persona_char_id and t.world_snapshot.parties:
                remapped_parties = [
                    resolve_legacy_party_record(p, persona_char_id)
                    for p in t.world_snapshot.parties
                ]
                if remapped_parties != t.world_snapshot.parties:
                    t.world_snapshot = t.world_snapshot.model_copy(
                        update={"parties": remapped_parties}
                    )
            t.character_states = states_by_turn.get(
                t.id,
                {t.character_state.character_id: t.character_state}
                if t.character_state is not None
                else {},
            )
            if t.character_state is not None and t.character_state.character_id in t.character_states:
                t.character_state = t.character_states[t.character_state.character_id]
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
                    ws.edge_block_overrides_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    ws.met_character_ids_json,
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
                LEFT JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__', '__fast_travel__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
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
                    ws.edge_block_overrides_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    ws.met_character_ids_json,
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
                LEFT JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__', '__fast_travel__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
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
                    ws.edge_block_overrides_json,
                    ws.revealed_prop_ids_json,
                    ws.claimed_prop_ids_json,
                    ws.spawned_props_json,
                    ws.location_search_last_turn_depth_json,
                    ws.auto_spawned_prop_location_ids_json,
                    ws.parties_json,
                    ws.met_character_ids_json,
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
                LEFT JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
                    CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__', '__fast_travel__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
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
            raise DomainBadRequestError("Turn #0 cannot be bookmarked.")
        if turn.actor_id in SYNTHETIC_WAYPOINT_ACTORS:
            raise DomainBadRequestError("Map-move and fast-travel turns cannot be bookmarked.")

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
    def _parse_json_field_or(raw: str | None, default: Any) -> Any:
        if not raw:
            return default
        try:
            return json.loads(raw)
        except Exception:
            return default

    @classmethod
    def _parse_turn_cognitions_json(
        cls, r: sqlite3.Row, base_cog: CognitionBlock
    ) -> tuple[dict[str, CognitionBlock], dict[str, str]]:
        cognitions_map: dict[str, CognitionBlock] = {}
        cognition_names: dict[str, str] = {}
        if "cognitions_json" in r.keys() and r["cognitions_json"]:
            parsed = cls._parse_json_field_or(r["cognitions_json"], None)
            try:
                if isinstance(parsed, dict) and "cognitions" in parsed:
                    cognitions_map = {
                        cid: CognitionBlock.model_validate(cdata)
                        for cid, cdata in parsed["cognitions"].items()
                    }
                    cognition_names = dict(parsed.get("character_names") or {})
                elif isinstance(parsed, dict):
                    cognitions_map = {
                        cid: CognitionBlock.model_validate(cdata)
                        for cid, cdata in parsed.items()
                    }
            except Exception:
                cognitions_map = {}
        if (
            not cognitions_map
            and r["actor_id"] not in NON_CHARACTER_ACTORS
            and not base_cog.skipped
        ):
            cognitions_map = {r["actor_id"]: base_cog}
        return cognitions_map, cognition_names

    @classmethod
    def _parse_turn_world_snapshot(cls, r: sqlite3.Row) -> WorldStateSnapshot:
        keys = r.keys()
        parties_list: list[PartyRecord] = []
        if "parties_json" in keys and r["parties_json"]:
            try:
                parties_list = [PartyRecord.model_validate(p) for p in json.loads(r["parties_json"])]
            except Exception:
                parties_list = []

        spawned_props_list: list[SpawnedLocationProp] = []
        if "spawned_props_json" in keys and r["spawned_props_json"]:
            try:
                spawned_props_list = [
                    SpawnedLocationProp.model_validate(sp)
                    for sp in json.loads(r["spawned_props_json"] or "[]")
                ]
            except Exception:
                spawned_props_list = []

        search_depths_map: dict[str, int] = {}
        if "location_search_last_turn_depth_json" in keys and r["location_search_last_turn_depth_json"]:
            raw_sd = cls._parse_json_field_or(r["location_search_last_turn_depth_json"], None)
            if isinstance(raw_sd, dict):
                try:
                    search_depths_map = {str(k): int(v) for k, v in raw_sd.items()}
                except Exception:
                    search_depths_map = {}

        def _row_json(col: str) -> Any:
            return json.loads(r[col] or "[]") if col in keys else []

        edge_overrides_map: dict[str, bool] = {}
        if "edge_block_overrides_json" in keys and r["edge_block_overrides_json"]:
            raw_ebo = cls._parse_json_field_or(r["edge_block_overrides_json"], None)
            if isinstance(raw_ebo, dict):
                edge_overrides_map = coerce_edge_block_overrides(raw_ebo)

        return WorldStateSnapshot(
            turn_id=r["id"],
            world_timestamp=r["world_timestamp"],
            active_location_id=r["active_location_id"],
            scene_flags=json.loads(r["scene_flags_json"] or "[]"),
            campaign_elapsed_minutes=int(r["campaign_elapsed_minutes"] or 0) if "campaign_elapsed_minutes" in keys else 0,
            visited_location_ids=_row_json("visited_location_ids_json"),
            visited_container_ids=_row_json("visited_container_ids_json"),
            revealed_lore_ids=_row_json("revealed_lore_ids_json"),
            revealed_edge_ids=_row_json("revealed_edge_ids_json"),
            edge_block_overrides=edge_overrides_map,
            revealed_prop_ids=_row_json("revealed_prop_ids_json"),
            claimed_prop_ids=_row_json("claimed_prop_ids_json"),
            spawned_props=spawned_props_list,
            location_search_last_turn_depth=search_depths_map,
            auto_spawned_prop_location_ids=_row_json("auto_spawned_prop_location_ids_json"),
            parties=parties_list,
            met_character_ids=_row_json("met_character_ids_json"),
        )

    @classmethod
    def _row_to_turn_node(cls, r: sqlite3.Row) -> TurnNodeRecord:
        keys = r.keys()
        post_json = r["post_turn_json"]
        base_cog = CognitionBlock.model_validate_json(r["cognition_json"])
        cognitions_map, cognition_names = cls._parse_turn_cognitions_json(r, base_cog)

        whispers_list = []
        if "whispers_json" in keys and r["whispers_json"]:
            try:
                whispers_list = [CharacterWhisper.model_validate(w) for w in json.loads(r["whispers_json"])]
            except Exception:
                whispers_list = []

        telemetry_obj: TurnTelemetry | None = None
        if "telemetry_json" in keys and r["telemetry_json"]:
            try:
                telemetry_obj = TurnTelemetry.model_validate_json(r["telemetry_json"])
            except Exception:
                telemetry_obj = None

        routing_obj: TurnRoutingDecision | None = None
        if "routing_json" in keys and r["routing_json"]:
            try:
                routing_obj = TurnRoutingDecision.model_validate_json(r["routing_json"])
            except Exception:
                routing_obj = None

        return TurnNodeRecord(
            id=r["id"],
            campaign_id=r["campaign_id"],
            parent_turn_id=r["parent_turn_id"],
            depth_index=r["depth_index"],
            user_message=r["user_message"],
            actor_id=r["actor_id"],
            pov_actor_id=(
                r["pov_actor_id"]
                if "pov_actor_id" in keys and r["pov_actor_id"]
                else None
            ),
            raw_prose=r["raw_prose"],
            original_raw_prose=r["original_raw_prose"] if "original_raw_prose" in keys and r["original_raw_prose"] else None,
            cognition=base_cog,
            cognitions=cognitions_map,
            cognition_character_names=cognition_names,
            whispers=whispers_list,
            pre_turn=PreTurnAnalysis.model_validate_json(r["pre_turn_json"]),
            post_turn=PostTurnStateDelta.model_validate_json(post_json) if post_json else None,
            world_snapshot=cls._parse_turn_world_snapshot(r),
            character_state=(
                _row_to_character_snapshot(
                    r, turn_id=r["id"], character_id=r["cs_character_id"], clear_pending_arrival_cue=False
                )
                if "cs_character_id" in keys and r["cs_character_id"] is not None
                else None
            ),
            recalled_items=[
                RecalledMemoryItem.model_validate(item) for item in json.loads(r["recalled_items_json"] or "[]")
            ],
            telemetry=telemetry_obj,
            routing=routing_obj,
            is_bookmarked=bool(r["is_bookmarked"]) if "is_bookmarked" in keys and r["is_bookmarked"] else False,
            user_note=r["user_note"] if "user_note" in keys and r["user_note"] else None,
            created_at=r["created_at"],
        )
