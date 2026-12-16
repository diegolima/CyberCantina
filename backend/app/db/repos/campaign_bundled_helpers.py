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
        SELECT 1 FROM campaigns WHERE character_id = ? AND id != ?
        LIMIT 1
        """,
        (character_id, campaign_id, character_id, campaign_id),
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
    if not l_row:
        return
    try:
        l_list = json.loads(l_row["met_character_ids_json"] or "[]")
    except Exception:
        l_list = []
    if not isinstance(l_list, list) or character_id not in l_list:
        return
    next_met = [cid for cid in l_list if cid != character_id]
    conn.execute(
        "UPDATE world_state_snapshots SET met_character_ids_json = ? WHERE turn_id = ?",
        (json.dumps(next_met), leaf_turn_id),
    )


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
