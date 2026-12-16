"""Lifecycle, met-character tracking, and cleanup helpers for campaign-created bundled cast."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.schemas.character import CharacterJoinMetadata


def collect_campaign_origin_character_ids_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
) -> list[str]:
    """Return character IDs created specifically for `campaign_id` (`origin_campaign_id = campaign_id`)."""
    rows = conn.execute(
        "SELECT id FROM characters WHERE origin_campaign_id = ?",
        (campaign_id,),
    ).fetchall()
    return [str(r["id"]) for r in rows if r["id"]]


def delete_campaign_origin_characters_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    *,
    char_ids: list[str] | None = None,
) -> list[str]:
    """Delete campaign-origin `characters` rows and their `vector_entries`, returning deleted IDs."""
    target_ids = (
        list(char_ids)
        if char_ids is not None
        else collect_campaign_origin_character_ids_conn(conn, campaign_id)
    )
    if not target_ids:
        return []
    placeholders = ",".join("?" for _ in target_ids)
    conn.execute(
        f"DELETE FROM vector_entries WHERE character_id IN ({placeholders})",
        tuple(target_ids),
    )
    conn.execute(
        f"DELETE FROM characters WHERE id IN ({placeholders})",
        tuple(target_ids),
    )
    return target_ids


def prune_origin_character_if_unreferenced_conn(
    conn: sqlite3.Connection,
    repo: Any,
    campaign_id: str,
    character_id: str,
) -> bool:
    """Hard-delete a campaign-created character if it has no remaining references in `campaign_id`."""
    row = conn.execute(
        "SELECT origin_campaign_id FROM characters WHERE id = ?",
        (character_id,),
    ).fetchone()
    if not row or row["origin_campaign_id"] != campaign_id:
        return False
    other_ref = conn.execute(
        """
        SELECT 1 FROM campaign_characters WHERE character_id = ? AND campaign_id != ?
        UNION ALL
        SELECT 1 FROM campaigns
        WHERE (character_id = ? OR persona_character_id = ? OR active_pov_actor_id = ?) AND id != ?
        UNION ALL
        SELECT 1 FROM turn_nodes WHERE pov_actor_id = ? AND campaign_id != ?
        LIMIT 1
        """,
        (
            character_id,
            campaign_id,
            character_id,
            character_id,
            character_id,
            campaign_id,
            character_id,
            campaign_id,
        ),
    ).fetchone()
    if other_ref:
        return False
    conn.execute("DELETE FROM vector_entries WHERE character_id = ?", (character_id,))
    conn.execute("DELETE FROM characters WHERE id = ?", (character_id,))
    repo._delete_character_media(character_id)
    return True


def cleanup_unreferenced_removed_character_conn(
    conn: sqlite3.Connection,
    repo: Any,
    campaign_id: str,
    character_id: str,
) -> None:
    """Prune campaign_characters, memories, vectors, and unreferenced origin NPCs after undo."""
    still_in_campaign = conn.execute(
        """
        SELECT 1 FROM character_states cs
        JOIN turn_nodes t ON t.id = cs.turn_id
        WHERE t.campaign_id = ? AND cs.character_id = ?
        LIMIT 1
        """,
        (campaign_id, character_id),
    ).fetchone()
    if still_in_campaign:
        return
    conn.execute(
        "DELETE FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
        (campaign_id, character_id),
    )
    conn.execute(
        "DELETE FROM campaign_character_memories WHERE campaign_id = ? AND character_id = ?",
        (campaign_id, character_id),
    )
    conn.execute(
        """
        DELETE FROM vector_entries
        WHERE campaign_id = ? AND source_type = 'character_shard' AND character_id = ?
        """,
        (campaign_id, character_id),
    )
    prune_origin_character_if_unreferenced_conn(conn, repo, campaign_id, character_id)


def union_leaf_met_character_id_conn(
    conn: sqlite3.Connection,
    turn_id: str,
    character_id: str,
) -> None:
    """Ensure `character_id` is included in `world_state_snapshots.met_character_ids_json` for `turn_id`."""
    row = conn.execute(
        "SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = ?",
        (turn_id,),
    ).fetchone()
    if not row:
        return
    try:
        parsed = json.loads(row["met_character_ids_json"] or "[]")
    except Exception:
        parsed = []
    met_ids = [str(cid) for cid in parsed if isinstance(cid, str) and cid.strip()] if isinstance(parsed, list) else []
    if character_id in met_ids:
        return
    met_ids.append(character_id)
    conn.execute(
        "UPDATE world_state_snapshots SET met_character_ids_json = ? WHERE turn_id = ?",
        (json.dumps(met_ids), turn_id),
    )


def reconcile_leaf_met_character_ids_on_undo_conn(
    conn: sqlite3.Connection,
    leaf_turn_id: str,
    parent_turn_id: str | None,
    character_id: str,
) -> None:
    """Remove `character_id` from `leaf_turn`'s met list when undoing a leaf add unless met by `parent_turn`."""
    if parent_turn_id:
        p_row = conn.execute(
            "SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = ?",
            (parent_turn_id,),
        ).fetchone()
        if p_row:
            try:
                p_list = json.loads(p_row["met_character_ids_json"] or "[]")
            except Exception:
                p_list = []
            if isinstance(p_list, list) and character_id in p_list:
                return
    l_row = conn.execute(
        "SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = ?",
        (leaf_turn_id,),
    ).fetchone()
    if l_row:
        try:
            l_list = json.loads(l_row["met_character_ids_json"] or "[]")
        except Exception:
            l_list = []
        if isinstance(l_list, list) and character_id in l_list:
            next_met = [cid for cid in l_list if cid != character_id]
            conn.execute(
                "UPDATE world_state_snapshots SET met_character_ids_json = ? WHERE turn_id = ?",
                (json.dumps(next_met), leaf_turn_id),
            )

    parent_met_by_actor: dict[str, set[str]] = {}
    if parent_turn_id:
        for p_cs in conn.execute(
            "SELECT character_id, discovered_state_json FROM character_states WHERE turn_id = ?",
            (parent_turn_id,),
        ).fetchall():
            try:
                p_disc = json.loads(p_cs["discovered_state_json"] or "{}")
            except Exception:
                p_disc = {}
            if isinstance(p_disc, dict):
                parent_met_by_actor[str(p_cs["character_id"])] = {
                    str(m) for m in (p_disc.get("met_character_ids") or ()) if m
                }
    for l_cs in conn.execute(
        "SELECT character_id, discovered_state_json FROM character_states WHERE turn_id = ?",
        (leaf_turn_id,),
    ).fetchall():
        cid_key = str(l_cs["character_id"])
        if character_id in parent_met_by_actor.get(cid_key, set()):
            continue
        try:
            l_disc = json.loads(l_cs["discovered_state_json"] or "{}")
        except Exception:
            continue
        if not isinstance(l_disc, dict):
            continue
        met_list = l_disc.get("met_character_ids")
        if not isinstance(met_list, list) or character_id not in met_list:
            continue
        l_disc["met_character_ids"] = [m for m in met_list if m != character_id]
        conn.execute(
            "UPDATE character_states SET discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
            (json.dumps(l_disc), leaf_turn_id, cid_key),
        )


def _chunked(items: list[str], size: int = 500) -> list[list[str]]:
    """Split a list of IDs into SQLite parameter-safe batches."""
    return [items[i : i + size] for i in range(0, len(items), size)]


def _prune_vector_superseded_turn_ids(
    conn: sqlite3.Connection,
    turn_ids: list[str],
    *,
    campaign_id: str | None = None,
) -> None:
    """Clear or prune deleted turn_ids from vector_entries supersession columns."""
    if not turn_ids:
        return
    deleted_set = set(turn_ids)
    for batch in _chunked(turn_ids):
        placeholders = ",".join("?" for _ in batch)
        if campaign_id is not None:
            conn.execute(
                f"UPDATE vector_entries SET superseded_at_turn_id = NULL WHERE campaign_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
        else:
            conn.execute(
                f"UPDATE vector_entries SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )

    if campaign_id is not None:
        rows = conn.execute(
            "SELECT id, superseded_at_turn_ids_json FROM vector_entries WHERE campaign_id = ? AND superseded_at_turn_ids_json IS NOT NULL",
            (campaign_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, superseded_at_turn_ids_json FROM vector_entries WHERE superseded_at_turn_ids_json IS NOT NULL"
        ).fetchall()

    for row in rows:
        try:
            raw_list = json.loads(row["superseded_at_turn_ids_json"] or "[]")
        except Exception:
            raw_list = []
        if not isinstance(raw_list, list):
            continue
        filtered = [tid for tid in raw_list if isinstance(tid, str) and tid not in deleted_set]
        if len(filtered) != len(raw_list):
            next_json = json.dumps(filtered) if filtered else None
            conn.execute(
                "UPDATE vector_entries SET superseded_at_turn_ids_json = ? WHERE id = ?",
                (next_json, row["id"]),
            )


def _delete_campaign_rows(conn: sqlite3.Connection, campaign_id: str) -> list[str]:
    """Delete a campaign, its turn tree, campaign-origin cast rows, vectors, and spatial deltas."""
    origin_char_ids = collect_campaign_origin_character_ids_conn(conn, campaign_id)
    turn_ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM turn_nodes WHERE campaign_id = ?", (campaign_id,)
        ).fetchall()
    ]

    conn.execute("DELETE FROM vector_entries WHERE campaign_id = ?", (campaign_id,))
    if origin_char_ids:
        for batch in _chunked(origin_char_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM vector_entries WHERE character_id IN ({placeholders})",
                batch,
            )
    if turn_ids:
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM vector_entries WHERE anchor_turn_id IN ({placeholders})",
                batch,
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE location_id IN (
                    SELECT id FROM location_nodes WHERE created_at_turn_id IN ({placeholders})
                )
                """,
                batch,
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE container_id IN (
                    SELECT id FROM location_containers WHERE created_at_turn_id IN ({placeholders})
                )
                """,
                batch,
            )

    conn.execute("DELETE FROM turn_nodes WHERE campaign_id = ?", (campaign_id,))
    conn.execute("DELETE FROM campaign_characters WHERE campaign_id = ?", (campaign_id,))
    conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))

    if turn_ids:
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"UPDATE location_edges SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )
            conn.execute(
                f"UPDATE location_nodes SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )
        _prune_vector_superseded_turn_ids(conn, turn_ids)
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_edges WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_nodes WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_containers WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )

    return delete_campaign_origin_characters_conn(conn, campaign_id, char_ids=origin_char_ids)


def build_join_metadata_for_add(
    *,
    leaf_turn_id: str,
    leaf_depth: int,
    target_loc_id: str,
    active_loc_id: str,
    entry_mode: str,
    suppress_arrival_cue: bool,
    witness_tid: str | None,
    witness_depth: int | None,
) -> CharacterJoinMetadata:
    """Construct `CharacterJoinMetadata` honoring `entry_mode` and `suppress_arrival_cue`."""
    if entry_mode == "present_for_stay":
        return CharacterJoinMetadata(
            joined_at_turn_id=leaf_turn_id,
            joined_at_depth=max(0, int(leaf_depth)),
            join_location_id=target_loc_id,
            entry_mode="present_for_stay",
            witness_from_turn_id=witness_tid,
            witness_from_depth=witness_depth,
            arrival_cue_pending=False,
        )
    return CharacterJoinMetadata(
        joined_at_turn_id=leaf_turn_id,
        joined_at_depth=max(0, int(leaf_depth)),
        join_location_id=target_loc_id,
        entry_mode="arrived",
        witness_from_turn_id=None,
        witness_from_depth=None,
        arrival_cue_pending=(target_loc_id == active_loc_id and not suppress_arrival_cue),
    )


def persist_joined_character_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    leaf_turn: Any,
    world: Any,
    char: Any,
    target_loc_id: str,
    active_loc_id: str,
    resolved_want: str,
    resolved_plan: str,
    joined_care: Any,
    joined_objective: Any,
    built_plan: Any,
    join_meta: CharacterJoinMetadata,
    persona_character_id: str | None,
    active_pov_actor_id: str | None,
    now: str,
) -> None:
    """Persist campaign_characters, initial character_states with seeded discovery, and POV met sync."""
    from app.db.repos.base import (
        _dump_arc_objective_json,
        _dump_care_state_json,
        _dump_join_meta_json,
        _dump_movement_plan_json,
    )
    from app.db.repos.fog_of_war import merge_discovered_states, seed_character_discovered_state
    from app.schemas.character import CharacterDiscoveredState, dump_items_json

    peer_locations = {
        cid: st.current_location_id for cid, st in leaf_turn.character_states.items()
    }
    in_transit_peers = {
        cid
        for cid, st in leaf_turn.character_states.items()
        if st.movement_plan is not None and st.movement_plan.in_transit
    }
    joined_discovered = seed_character_discovered_state(
        character_id=char.id,
        start_location_id=target_loc_id,
        world=world,
        equipped=char.equipped,
        inventory=char.inventory,
        movement_plan=built_plan,
        default_routine=getattr(char, "default_routine", None),
        peer_locations=peer_locations,
        in_transit_ids=in_transit_peers,
        parties=leaf_turn.world_snapshot.parties,
        persona_character_id=persona_character_id,
        is_active_pov=False,
    )
    conn.execute(
        """
        INSERT INTO campaign_characters (
            campaign_id, character_id, joined_at_turn_id, is_retired, retired_at_turn_id, created_at
        )
        VALUES (?, ?, ?, 0, NULL, ?)
        ON CONFLICT(campaign_id, character_id) DO UPDATE SET
            is_retired = 0,
            retired_at_turn_id = NULL
        """,
        (campaign_id, char.id, leaf_turn.id, now),
    )
    conn.execute(
        """
        INSERT INTO character_states (
            turn_id, character_id, current_location_id, mood_label,
            valence, arousal, active_want, active_plan, relationship_notes_json,
            equipped_json, inventory_json, affective_state_json, arc_objective_json,
            movement_plan_json, join_meta_json, discovered_state_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            leaf_turn.id,
            char.id,
            target_loc_id,
            char.baseline_psyche.mood_label,
            char.baseline_psyche.valence,
            char.baseline_psyche.arousal,
            resolved_want,
            resolved_plan,
            json.dumps({"user": "Acquaintance / Uncertain trust"}),
            dump_items_json(char.equipped),
            dump_items_json(char.inventory),
            _dump_care_state_json(joined_care),
            _dump_arc_objective_json(joined_objective),
            _dump_movement_plan_json(built_plan),
            _dump_join_meta_json(join_meta),
            joined_discovered.model_dump_json(),
        ),
    )
    if target_loc_id == active_loc_id:
        union_leaf_met_character_id_conn(conn, leaf_turn.id, char.id)
        active_pov_id = active_pov_actor_id or persona_character_id
        if active_pov_id and active_pov_id in leaf_turn.character_states:
            pov_st = leaf_turn.character_states[active_pov_id]
            updated_pov_disc = merge_discovered_states(
                pov_st.discovered_state,
                CharacterDiscoveredState(met_character_ids=[char.id]),
            )
            conn.execute(
                "UPDATE character_states SET discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
                (updated_pov_disc.model_dump_json(), leaf_turn.id, active_pov_id),
            )


def reconcile_parties_on_character_removal(
    *,
    character_id: str,
    leaf_turn: Any,
    name_map: dict[str, str],
    persona_character_id: str | None = None,
    active_pov_actor_id: str | None = None,
) -> tuple[list[Any], bool, dict[str, Any]]:
    """Shrink or dissolve affected leaf parties when removing or retiring an actor."""
    from app.engine.parties import default_party_name, elect_party_leader
    from app.schemas.actor_identity import is_controlled_actor
    from app.schemas.party import MovementPlan, PartyRecord

    reconciled_parties: list[PartyRecord] = []
    parties_changed = False
    solo_plan_transfers: dict[str, MovementPlan] = {}
    for party in leaf_turn.world_snapshot.parties or ():
        if character_id not in party.member_ids:
            reconciled_parties.append(party)
            continue
        parties_changed = True
        remaining = [mid for mid in party.member_ids if mid != character_id]
        controlled_leader = next(
            (
                mid
                for mid in remaining
                if is_controlled_actor(mid, persona_character_id, active_pov_actor_id)
            ),
            None,
        )
        if controlled_leader is not None:
            if len(remaining) >= 2:
                reconciled_parties.append(
                    party.model_copy(
                        update={"member_ids": remaining, "leader_id": controlled_leader}
                    )
                )
        elif len(remaining) >= 2:
            next_leader = elect_party_leader(remaining, current_leader_id=party.leader_id)
            reconciled_parties.append(
                party.model_copy(
                    update={
                        "member_ids": remaining,
                        "leader_id": next_leader,
                        "name": default_party_name(remaining, name_map),
                    }
                )
            )
        elif len(remaining) == 1 and party.movement_plan is not None:
            sole_id = remaining[0]
            sole_st = leaf_turn.character_states.get(sole_id)
            if sole_st is not None and sole_st.movement_plan is None:
                solo_plan_transfers[sole_id] = party.movement_plan
    return reconciled_parties, parties_changed, solo_plan_transfers


def apply_character_retirement_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    character_id: str,
    leaf_turn: Any,
    name_map: dict[str, str],
    now: str,
    persona_character_id: str | None = None,
    active_pov_actor_id: str | None = None,
) -> None:
    """Mark campaign_characters.is_retired=1 and shrink affected leaf parties without altering history."""
    from app.db.repos.base import _dump_movement_plan_json

    reconciled_parties, parties_changed, solo_plan_transfers = (
        reconcile_parties_on_character_removal(
            character_id=character_id,
            leaf_turn=leaf_turn,
            name_map=name_map,
            persona_character_id=persona_character_id,
            active_pov_actor_id=active_pov_actor_id,
        )
    )

    conn.execute(
        """
        INSERT INTO campaign_characters (
            campaign_id, character_id, joined_at_turn_id, is_retired, retired_at_turn_id, created_at
        )
        VALUES (?, ?, ?, 1, ?, ?)
        ON CONFLICT(campaign_id, character_id) DO UPDATE SET
            is_retired = 1,
            retired_at_turn_id = ?
        """,
        (campaign_id, character_id, leaf_turn.id, leaf_turn.id, now, leaf_turn.id),
    )
    if parties_changed:
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (json.dumps([p.model_dump() for p in reconciled_parties]), leaf_turn.id),
        )
    for sole_id, transferred_plan in solo_plan_transfers.items():
        conn.execute(
            "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (_dump_movement_plan_json(transferred_plan), leaf_turn.id, sole_id),
        )


def require_campaign_row_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    owner_id: str | None = None,
) -> None:
    """Raise KeyError if campaign_id (scoped to owner_id when supplied) does not exist."""
    if owner_id is not None:
        row = conn.execute(
            "SELECT id FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
    else:
        row = conn.execute("SELECT id FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    if not row:
        raise KeyError(f"Campaign '{campaign_id}' not found")


def load_active_branch_turn_ids_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    active_leaf_turn_id: str | None,
) -> set[str]:
    """Return all turn IDs on the active branch ending at `active_leaf_turn_id`."""
    if not active_leaf_turn_id:
        return set()
    rows = conn.execute(
        """
        WITH RECURSIVE branch_path AS (
            SELECT id, parent_turn_id
            FROM turn_nodes
            WHERE id = ? AND campaign_id = ?
            UNION ALL
            SELECT t.id, t.parent_turn_id
            FROM turn_nodes t
            JOIN branch_path bp ON t.id = bp.parent_turn_id
            WHERE t.campaign_id = ?
        )
        SELECT id FROM branch_path
        """,
        (active_leaf_turn_id, campaign_id, campaign_id),
    ).fetchall()
    return {str(row["id"]) for row in rows}


def is_character_retired_on_branch(
    is_retired: Any,
    retired_at_turn_id: Any,
    valid_turn_ids: set[str],
) -> bool:
    """Return True iff a character is retired on the active branch (`valid_turn_ids`)."""
    if not is_retired:
        return False
    if retired_at_turn_id is None:
        return True
    clean_ret = str(retired_at_turn_id).strip()
    return not clean_ret or clean_ret in valid_turn_ids


def load_campaign_record_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    owner_id: str | None,
    hydrate_persona_fn: Any,
):
    """Fetch and hydrate a CampaignRecord (participants, persona snapshot, world settings, POV state)."""
    from app.db.repos.campaign_defaults import resolve_campaign_world_settings_and_portrait
    from app.schemas.persona import PersonaRecord, get_default_persona
    from app.schemas.turn import CampaignRecord

    if owner_id is not None:
        r = conn.execute(
            """
            SELECT c.*,
                   w.name AS joined_world_name,
                   ch.name AS joined_character_name,
                   ch.portraits_json AS joined_character_portraits_json
            FROM campaigns c
            LEFT JOIN worlds w ON w.id = c.world_id
            LEFT JOIN characters ch ON ch.id = c.character_id
            WHERE c.id = ? AND c.owner_id = ?
            """,
            (campaign_id, owner_id),
        ).fetchone()
    else:
        r = conn.execute(
            """
            SELECT c.*,
                   w.name AS joined_world_name,
                   ch.name AS joined_character_name,
                   ch.portraits_json AS joined_character_portraits_json
            FROM campaigns c
            LEFT JOIN worlds w ON w.id = c.world_id
            LEFT JOIN characters ch ON ch.id = c.character_id
            WHERE c.id = ?
            """,
            (campaign_id,),
        ).fetchone()
    if not r:
        raise KeyError(f"Campaign '{campaign_id}' not found")
    keys = r.keys()
    valid_turn_ids = load_active_branch_turn_ids_conn(
        conn, campaign_id, r["active_leaf_turn_id"]
    )
    cc_rows = conn.execute(
        """
        SELECT cc.character_id, cc.is_retired, cc.retired_at_turn_id
        FROM campaign_characters cc
        LEFT JOIN characters ch ON ch.id = cc.character_id
        WHERE cc.campaign_id = ?
          AND COALESCE(ch.character_scope, 'library') != 'campaign_persona'
        ORDER BY cc.created_at ASC
        """,
        (campaign_id,),
    ).fetchall()
    participant_ids = [
        row["character_id"]
        for row in cc_rows
        if not is_character_retired_on_branch(
            row["is_retired"], row["retired_at_turn_id"], valid_turn_ids
        )
    ]
    retired_primary = False
    if r["character_id"]:
        prim_cc = conn.execute(
            "SELECT is_retired, retired_at_turn_id FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
            (campaign_id, r["character_id"]),
        ).fetchone()
        if prim_cc is not None:
            retired_primary = is_character_retired_on_branch(
                prim_cc["is_retired"], prim_cc["retired_at_turn_id"], valid_turn_ids
            )
    if r["character_id"] and not retired_primary and r["character_id"] not in participant_ids:
        participant_ids.insert(0, r["character_id"])
    preset_id = r["prompt_preset_id"] if "prompt_preset_id" in keys else None
    persona_id = r["persona_id"] if "persona_id" in keys else None
    persona_character_id = r["persona_character_id"] if "persona_character_id" in keys else None
    active_pov_actor_id = r["active_pov_actor_id"] if "active_pov_actor_id" in keys else None
    persona_snapshot = None
    if "persona_snapshot_json" in keys and r["persona_snapshot_json"]:
        try:
            persona_snapshot = PersonaRecord.model_validate_json(r["persona_snapshot_json"])
        except Exception:
            pass
    if persona_snapshot is not None:
        persona_snapshot = hydrate_persona_fn(conn, [persona_snapshot])[0]
    is_char_start_campaign = (
        persona_snapshot is None
        and not persona_id
        and not persona_character_id
        and bool(active_pov_actor_id)
    )
    if persona_snapshot is None and not is_char_start_campaign:
        default_p = get_default_persona(
            owner_id=r["owner_id"] if "owner_id" in keys and r["owner_id"] else "default_user"
        )
        persona_snapshot = default_p
        if not persona_id:
            persona_id = default_p.id
    world_settings, joined_portrait_url = resolve_campaign_world_settings_and_portrait(
        conn,
        campaign_id=campaign_id,
        raw_world_settings_json=(
            r["world_settings_json"] if "world_settings_json" in keys else None
        ),
        raw_portraits_json=(
            r["joined_character_portraits_json"]
            if "joined_character_portraits_json" in keys
            else None
        ),
        participant_count=len(participant_ids),
    )
    return CampaignRecord(
        id=r["id"],
        name=r["name"],
        world_id=r["world_id"],
        character_id=r["character_id"],
        world_name=r["joined_world_name"] if "joined_world_name" in keys else None,
        character_name=r["joined_character_name"] if "joined_character_name" in keys else None,
        character_portrait_url=joined_portrait_url,
        persona_id=persona_id,
        persona_character_id=persona_character_id,
        active_pov_actor_id=active_pov_actor_id,
        persona_snapshot=persona_snapshot,
        participant_character_ids=participant_ids,
        active_leaf_turn_id=r["active_leaf_turn_id"],
        prompt_preset_id=preset_id,
        world_settings=world_settings,
        pov_replay_mode=("cut" if ("pov_replay_mode" in keys and r["pov_replay_mode"] == "cut") else "replay"),
        pov_cut_anchor_turn_id=r["pov_cut_anchor_turn_id"] if "pov_cut_anchor_turn_id" in keys else None,
        created_at=r["created_at"],
    )
