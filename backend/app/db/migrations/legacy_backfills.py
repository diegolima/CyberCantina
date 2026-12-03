"""Idempotent legacy row backfills and built-in prompt preset synchronization."""

from __future__ import annotations

from collections.abc import Callable
import json
import re
import sqlite3
from typing import Any

from app.db.repos.base import utc_now_iso
from app.prompts import BUILTIN_PRESETS

_WORN_PREFIX_RE = re.compile(r"^\[(?:worn|equipped)\]\s*", re.IGNORECASE)


def backfill_character_versions(conn: sqlite3.Connection) -> None:
    """Create initial version 1 snapshots for characters missing version history."""
    unversioned_chars = conn.execute(
        """
        SELECT c.* FROM characters c
        WHERE NOT EXISTS (
            SELECT 1 FROM character_versions cv WHERE cv.character_id = c.id
        )
        """
    ).fetchall()
    for r in unversioned_chars:
        c_id = r["id"]
        r_keys = r.keys()
        shards = json.loads(r["memory_shards_json"] if "memory_shards_json" in r_keys else "[]")
        char_data = {
            "id": c_id,
            "world_id": r["world_id"],
            "name": r["name"],
            "tagline": r["tagline"],
            "physical_appearance": r["physical_appearance"] if "physical_appearance" in r_keys else "",
            "core_persona": r["core_persona"],
            "initial_message": r["initial_message"] if "initial_message" in r_keys else "",
            "equipped": json.loads(r["equipped_json"] if "equipped_json" in r_keys else "[]"),
            "inventory": json.loads(r["inventory_json"] if "inventory_json" in r_keys else "[]"),
            "voice_anchors": json.loads(r["voice_anchors_json"] if "voice_anchors_json" in r_keys else "[]"),
            "baseline_psyche": json.loads(r["baseline_psyche_json"]),
            "memory_shards": shards,
            "tags": json.loads(r["tags_json"]) if "tags_json" in r_keys and r["tags_json"] else [],
            "creator": r["creator"] if "creator" in r_keys and r["creator"] else "",
            "creator_notes": r["creator_notes"] if "creator_notes" in r_keys and r["creator_notes"] else "",
            "version": r["version"] if "version" in r_keys and r["version"] is not None else 1,
            "pending_deletion": bool(r["pending_deletion"]) if "pending_deletion" in r_keys else False,
            "created_at": r["created_at"],
        }
        cver_id = f"cver_{c_id}_{char_data['version']}"
        conn.execute(
            """
            INSERT OR IGNORE INTO character_versions (id, character_id, version, data_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (cver_id, c_id, char_data["version"], json.dumps(char_data), r["created_at"]),
        )


def backfill_user_default_personas(
    conn: sqlite3.Connection,
    ensure_default_persona: Callable[[sqlite3.Connection, str], Any],
) -> None:
    """Purge ownerless legacy personas and ensure every user/campaign has a default persona."""
    conn.execute("DELETE FROM personas WHERE owner_id IS NULL")
    user_table_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if not user_table_exists:
        return
    user_rows = conn.execute("SELECT id FROM users").fetchall()
    for u in user_rows:
        uid = u["id"]
        def_persona = ensure_default_persona(conn, uid)
        conn.execute(
            """
            UPDATE campaigns
            SET persona_id = ?,
                persona_snapshot_json = ?
            WHERE owner_id = ? AND (persona_id IS NULL OR persona_snapshot_json IS NULL)
            """,
            (def_persona.id, def_persona.model_dump_json(), uid),
        )


def sync_builtin_prompt_presets(conn: sqlite3.Connection) -> None:
    """Keep built-in system prompt presets synchronized with BUILTIN_PRESETS on every boot."""
    now_iso = utc_now_iso()
    for p in BUILTIN_PRESETS:
        row = conn.execute("SELECT id FROM prompt_presets WHERE id = ?", (p["id"],)).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO prompt_presets (id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at)
                VALUES (?, NULL, ?, ?, 1, ?, ?, ?)
                """,
                (p["id"], p["name"], p["description"], json.dumps(p["prompts"]), now_iso, now_iso),
            )
        else:
            conn.execute(
                """
                UPDATE prompt_presets
                SET prompts_json = ?, description = ?, updated_at = ?
                WHERE id = ? AND is_builtin = 1
                """,
                (json.dumps(p["prompts"]), p["description"], now_iso, p["id"]),
            )


def backfill_visited_locations(conn: sqlite3.Connection) -> None:
    """One-shot backfill marking visible branch locations as visited when adding the column."""
    existing_ws = conn.execute(
        """
        SELECT ws.turn_id, ws.active_location_id, t.campaign_id, c.world_id
        FROM world_state_snapshots ws
        JOIN turn_nodes t ON t.id = ws.turn_id
        JOIN campaigns c ON c.id = t.campaign_id
        """
    ).fetchall()
    if not existing_ws:
        return
    all_turn_parents = {
        r["id"]: r["parent_turn_id"]
        for r in conn.execute("SELECT id, parent_turn_id FROM turn_nodes").fetchall()
    }
    world_locs_cache: dict[str, list[sqlite3.Row]] = {}
    for ws_row in existing_ws:
        w_id = ws_row["world_id"]
        if w_id not in world_locs_cache:
            world_locs_cache[w_id] = conn.execute(
                "SELECT id, created_at_turn_id FROM location_nodes WHERE world_id = ?",
                (w_id,),
            ).fetchall()
        branch_ids: set[str] = set()
        curr_tid: str | None = ws_row["turn_id"]
        while curr_tid and curr_tid not in branch_ids:
            branch_ids.add(curr_tid)
            curr_tid = all_turn_parents.get(curr_tid)
        visited_ids: list[str] = []
        seen_vis: set[str] = set()
        for loc_r in world_locs_cache[w_id]:
            c_tid = loc_r["created_at_turn_id"]
            if c_tid is None or c_tid in branch_ids:
                lid = loc_r["id"]
                if lid not in seen_vis:
                    seen_vis.add(lid)
                    visited_ids.append(lid)
        active_lid = ws_row["active_location_id"]
        if active_lid and active_lid not in seen_vis:
            visited_ids.append(active_lid)
        conn.execute(
            "UPDATE world_state_snapshots SET visited_location_ids_json = ? WHERE turn_id = ?",
            (json.dumps(visited_ids), ws_row["turn_id"]),
        )


def backfill_visited_containers(conn: sqlite3.Connection) -> None:
    """One-shot backfill deriving visited ancestor containers when adding the column."""
    cont_parent_map = {
        r["id"]: r["parent_container_id"]
        for r in conn.execute("SELECT id, parent_container_id FROM location_containers").fetchall()
    }
    loc_cont_map = {
        r["id"]: r["container_id"]
        for r in conn.execute("SELECT id, container_id FROM location_nodes").fetchall()
    }
    for ws_row in conn.execute(
        "SELECT turn_id, visited_location_ids_json, active_location_id FROM world_state_snapshots"
    ).fetchall():
        try:
            vis_locs = json.loads(ws_row["visited_location_ids_json"] or "[]")
        except Exception:
            vis_locs = []
        if ws_row["active_location_id"] and ws_row["active_location_id"] not in vis_locs:
            vis_locs.append(ws_row["active_location_id"])
        vis_conts: list[str] = []
        seen_conts: set[str] = set()
        for lid in vis_locs:
            cid = loc_cont_map.get(lid)
            chain: list[str] = []
            loop_guard: set[str] = set()
            while cid and cid not in loop_guard:
                loop_guard.add(cid)
                chain.append(cid)
                cid = cont_parent_map.get(cid)
            for anc in reversed(chain):
                if anc not in seen_conts:
                    seen_conts.add(anc)
                    vis_conts.append(anc)
        if vis_conts:
            conn.execute(
                "UPDATE world_state_snapshots SET visited_container_ids_json = ? WHERE turn_id = ?",
                (json.dumps(vis_conts), ws_row["turn_id"]),
            )


def _split_worn_items(inv: list[Any], eq: list[Any]) -> tuple[list[Any], list[Any], bool]:
    new_inv: list[Any] = []
    new_eq = list(eq)
    modified = False
    for item in inv:
        item_name = (
            item.get("name", "")
            if isinstance(item, dict)
            else (item if isinstance(item, str) else "")
        )
        if isinstance(item_name, str) and _WORN_PREFIX_RE.match(item_name):
            clean_item = _WORN_PREFIX_RE.sub("", item_name).strip()
            if clean_item:
                existing_names = {
                    (e.get("name", "") if isinstance(e, dict) else str(e)).strip().lower()
                    for e in new_eq
                }
                if clean_item.lower() not in existing_names:
                    new_eq.append(
                        {**item, "name": clean_item} if isinstance(item, dict) else clean_item
                    )
            modified = True
        else:
            new_inv.append(item)
    return new_inv, new_eq, modified


def migrate_worn_inventory_items(conn: sqlite3.Connection) -> None:
    """Move legacy `[Worn]` / `[Equipped]` items out of inventory_json into equipped_json."""
    for row in conn.execute("SELECT id, inventory_json, equipped_json FROM characters").fetchall():
        new_inv, new_eq, modified = _split_worn_items(
            json.loads(row["inventory_json"] or "[]"),
            json.loads(row["equipped_json"] or "[]"),
        )
        if modified:
            conn.execute(
                "UPDATE characters SET equipped_json = ?, inventory_json = ? WHERE id = ?",
                (json.dumps(new_eq), json.dumps(new_inv), row["id"]),
            )

    for row in conn.execute(
        "SELECT turn_id, character_id, inventory_json, equipped_json FROM character_states"
    ).fetchall():
        new_inv, new_eq, modified = _split_worn_items(
            json.loads(row["inventory_json"] or "[]"),
            json.loads(row["equipped_json"] or "[]"),
        )
        if modified:
            conn.execute(
                "UPDATE character_states SET equipped_json = ?, inventory_json = ? "
                "WHERE turn_id = ? AND character_id = ?",
                (json.dumps(new_eq), json.dumps(new_inv), row["turn_id"], row["character_id"]),
            )


def backfill_character_bios_and_defaults(conn: sqlite3.Connection) -> None:
    """Copy physical_appearance to character_bio before synthesizing Kira/blank defaults."""
    conn.execute(
        "UPDATE characters SET character_bio = physical_appearance "
        "WHERE character_bio = '' AND physical_appearance != ''"
    )

    kira_row = conn.execute(
        "SELECT id, initial_message, equipped_json, inventory_json "
        "FROM characters WHERE id = 'char_kira_vance'"
    ).fetchone()
    if kira_row:
        default_kira_msg = (
            "*Rain hammers against the armored glass of The Neon Rust, streaking the amber glow of the street signs "
            "into blurred ribbons. Inside, the cantina is nearly empty—just the low hum of the transformer and a slow "
            "tenor sax drifting from the corner holo-jukebox.*\n\n"
            "*Behind the scarred zinc bar, Kira Vance sets down a rag, the micro-servos in her chrome left fingers "
            "giving a faint, familiar whirr. Her hazel eyes flick past your shoulder toward the street camera monitor "
            "before settling on your face.*\n\n"
            "\"Door was supposed to be latched five minutes ago,\" *she says, sliding a clean tumbler across the counter "
            "without taking her eyes off you.* \"And you look like you just outran half of Sector 9. Talk to me—are we "
            "having a quiet drink, or do I need to warm up the surgical chair in the back?\""
        )
        default_kira_equipped = json.dumps(
            [
                "Dark charcoal utility tank top",
                "Oil-stained leather ripperdoc apron",
                "Heavy reinforced work boots",
            ]
        )
        default_kira_inv = json.dumps(
            [
                "Diagnostic medical penlight",
                "Concealed Vespera trauma med-injector",
            ]
        )
        if not kira_row["initial_message"]:
            conn.execute(
                "UPDATE characters SET initial_message = ? WHERE id = 'char_kira_vance'",
                (default_kira_msg,),
            )
        if not kira_row["equipped_json"] or kira_row["equipped_json"] == "[]":
            conn.execute(
                "UPDATE characters SET equipped_json = ? WHERE id = 'char_kira_vance'",
                (default_kira_equipped,),
            )
            conn.execute(
                "UPDATE character_states SET equipped_json = ? "
                "WHERE character_id = 'char_kira_vance' AND (equipped_json IS NULL OR equipped_json = '[]')",
                (default_kira_equipped,),
            )
        if not kira_row["inventory_json"] or kira_row["inventory_json"] == "[]":
            conn.execute(
                "UPDATE characters SET inventory_json = ? WHERE id = 'char_kira_vance'",
                (default_kira_inv,),
            )
            conn.execute(
                "UPDATE character_states SET inventory_json = ? "
                "WHERE character_id = 'char_kira_vance' AND (inventory_json IS NULL OR inventory_json = '[]')",
                (default_kira_inv,),
            )

    other_rows = conn.execute(
        "SELECT id, name, tagline, character_bio, physical_appearance, initial_message "
        "FROM characters WHERE (character_bio = '' AND physical_appearance = '') OR initial_message = ''"
    ).fetchall()
    for r in other_rows:
        new_bio = r["character_bio"] or r["physical_appearance"] or (
            f"{r['name']} has an observant, grounded presence shaped by their background ({r['tagline']})."
        )
        new_msg = r["initial_message"] or (
            f"*{r['name']} stands inside {{location_name}}. {{location_description}}*\n\n"
            f"\"You're late,\" *{r['name']} says quietly, eyes scanning the room.*"
        )
        conn.execute(
            "UPDATE characters SET character_bio = ?, initial_message = ? WHERE id = ?",
            (new_bio, new_msg, r["id"]),
        )


def backfill_campaign_characters(conn: sqlite3.Connection) -> None:
    """Populate missing campaign_characters join rows from campaigns and character_states."""
    conn.execute(
        """
        INSERT OR IGNORE INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at)
        SELECT id, character_id, NULL, created_at FROM campaigns
        """
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at)
        SELECT DISTINCT t.campaign_id, cs.character_id, t.id, t.created_at
        FROM character_states cs
        JOIN turn_nodes t ON t.id = cs.turn_id
        """
    )


def run_legacy_row_backfills(
    conn: sqlite3.Connection,
    *,
    added_columns: dict[str, set[str]],
    ensure_default_persona: Callable[[sqlite3.Connection, str], Any],
) -> None:
    """Execute ordered idempotent backfills and built-in preset synchronization."""
    backfill_character_versions(conn)
    backfill_user_default_personas(conn, ensure_default_persona)
    sync_builtin_prompt_presets(conn)
    ws_added = added_columns.get("world_state_snapshots", set())
    if "visited_location_ids_json" in ws_added:
        backfill_visited_locations(conn)
    if "visited_container_ids_json" in ws_added:
        backfill_visited_containers(conn)
    migrate_worn_inventory_items(conn)
    backfill_character_bios_and_defaults(conn)
    backfill_campaign_characters(conn)
