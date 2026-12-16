"""Branch-scoped spatial edge lock overrides and standing access SQLite helpers."""

from __future__ import annotations

from collections import deque
import json
import sqlite3
from typing import Any

from app.errors import DomainForbiddenError
from app.schemas.character import ItemInstance, coerce_item_list, dump_items_json
from app.schemas.party import MovementLinkOverride, MovementPlan, USER_PARTY_MEMBER_ID
from app.schemas.persona import PersonaItemInstance, PersonaRecord
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.spatial_links import (
    _dedupe_schema_link_overrides,
    directed_edge_key,
)
from app.schemas.world import canonical_edge_pair_key, is_edge_revealed


def walk_campaign_branch_turn_ids_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    leaf_turn_id: str,
) -> set[str]:
    """Walk parent pointers from `leaf_turn_id` to collect valid active-branch turn IDs."""
    valid_turn_ids: set[str] = set()
    cursor_tid: str | None = leaf_turn_id
    while cursor_tid and cursor_tid not in valid_turn_ids:
        valid_turn_ids.add(cursor_tid)
        row = conn.execute(
            "SELECT parent_turn_id FROM turn_nodes WHERE id = ? AND campaign_id = ?",
            (cursor_tid, campaign_id),
        ).fetchone()
        cursor_tid = str(row["parent_turn_id"]) if row and row["parent_turn_id"] else None
    return valid_turn_ids


def _branch_scope_clause(valid_turn_ids: set[str]) -> tuple[str, list[Any]]:
    tids = sorted(valid_turn_ids)
    if not tids:
        return "created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL", []
    placeholders = ",".join("?" for _ in tids)
    clause = (
        f"(created_at_turn_id IS NULL OR created_at_turn_id IN ({placeholders})) "
        f"AND (superseded_at_turn_id IS NULL OR superseded_at_turn_id NOT IN ({placeholders}))"
    )
    return clause, [*tids, *tids]


def _load_leaf_pov_discovery_for_reachability(
    conn: sqlite3.Connection,
    leaf_turn_id: str,
) -> tuple[set[str], set[str], str | None]:
    """Load active POV's revealed edges, visited locations, and active location with legacy fallback."""
    ws_row = conn.execute(
        """
        SELECT ws.revealed_edge_ids_json, ws.visited_location_ids_json, ws.active_location_id,
               cs.discovered_state_json AS pov_discovered_state_json,
               cs.current_location_id AS pov_current_location_id
        FROM world_state_snapshots ws
        JOIN turn_nodes tn ON tn.id = ws.turn_id
        JOIN campaigns c ON c.id = tn.campaign_id
        LEFT JOIN character_states cs
          ON cs.turn_id = ws.turn_id
         AND cs.character_id = COALESCE(c.active_pov_actor_id, c.persona_character_id)
        WHERE ws.turn_id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()
    revealed_ids: set[str] = set()
    visited_ids: set[str] = set()
    current_loc_id: str | None = None
    if not ws_row:
        return revealed_ids, visited_ids, current_loc_id
    ws_keys = ws_row.keys()
    pov_loc = ws_row["pov_current_location_id"] if "pov_current_location_id" in ws_keys else None
    current_loc_id = str(pov_loc or ws_row["active_location_id"] or "") or None
    pov_disc_raw = ws_row["pov_discovered_state_json"] if "pov_discovered_state_json" in ws_keys else None
    parsed_pov_disc: dict[str, Any] = {}
    if pov_disc_raw:
        try:
            loaded = json.loads(pov_disc_raw)
            if isinstance(loaded, dict):
                parsed_pov_disc = loaded
        except Exception:
            parsed_pov_disc = {}
    if parsed_pov_disc:
        revealed_ids.update(str(x) for x in (parsed_pov_disc.get("revealed_edge_ids") or ()) if x)
        visited_ids.update(str(x) for x in (parsed_pov_disc.get("visited_location_ids") or ()) if x)
        return revealed_ids, visited_ids, current_loc_id
    for col_name, target_set in (
        ("revealed_edge_ids_json", revealed_ids),
        ("visited_location_ids_json", visited_ids),
    ):
        if ws_row[col_name]:
            try:
                parsed_ids = json.loads(ws_row[col_name] or "[]")
                if isinstance(parsed_ids, list):
                    target_set.update(str(x) for x in parsed_ids if x)
            except Exception:
                pass
    return revealed_ids, visited_ids, current_loc_id


def validate_campaign_spatial_link_overrides_conn(
    conn: sqlite3.Connection,
    *,
    world_id: str,
    valid_turn_ids: set[str],
    links: list[MovementLinkOverride],
    unlock_lore: bool,
    leaf_turn_id: str,
    max_items: int = 64,
) -> list[MovementLinkOverride]:
    """Validate active-branch endpoints and enforce `!unlock_lore` secret-edge guards."""
    deduped = _dedupe_schema_link_overrides(links)[:max_items]
    if not deduped:
        return []

    clause, scope_params = _branch_scope_clause(valid_turn_ids)
    loc_rows = conn.execute(
        f"SELECT id, is_starting_location FROM location_nodes WHERE world_id = ? AND {clause}",
        [world_id, *scope_params],
    ).fetchall()
    active_loc_ids = {str(r["id"]) for r in loc_rows}
    start_loc_id: str | None = next(
        (str(r["id"]) for r in loc_rows if r["is_starting_location"]),
        str(loc_rows[0]["id"]) if loc_rows else None,
    )

    edge_rows = conn.execute(
        f"""
        SELECT id, from_location_id, to_location_id, is_secret
        FROM location_edges
        WHERE world_id = ? AND {clause}
        """,
        [world_id, *scope_params],
    ).fetchall()

    edges_by_dir: dict[tuple[str, str], list[tuple[str, bool]]] = {}
    all_edges_for_pairs: list[tuple[str, str, str, bool]] = []
    for er in edge_rows:
        eid = str(er["id"])
        src = str(er["from_location_id"])
        dst = str(er["to_location_id"])
        is_sec = bool(er["is_secret"])
        edges_by_dir.setdefault((src, dst), []).append((eid, is_sec))
        all_edges_for_pairs.append((eid, src, dst, is_sec))

    revealed_ids: set[str] = set()
    revealed_pairs: set[tuple[str, str]] = set()
    reachable_loc_ids: set[str] = set(active_loc_ids)
    if not unlock_lore:
        revealed_ids, visited_ids, current_loc_id = _load_leaf_pov_discovery_for_reachability(
            conn, leaf_turn_id
        )
        if revealed_ids:
            revealed_pairs = {
                canonical_edge_pair_key(src, dst)
                for eid, src, dst, _ in all_edges_for_pairs
                if eid in revealed_ids
            }
        adj: dict[str, list[str]] = {}
        for eid, src, dst, is_sec in all_edges_for_pairs:
            if src in active_loc_ids and dst in active_loc_ids:
                if (not is_sec) or is_edge_revealed(eid, src, dst, revealed_ids, revealed_pairs):
                    adj.setdefault(src, []).append(dst)
        reachable_loc_ids = set()
        if start_loc_id and start_loc_id in active_loc_ids:
            q: deque[str] = deque([start_loc_id])
            reachable_loc_ids.add(start_loc_id)
            while q:
                cur = q.popleft()
                for nxt in adj.get(cur, ()):
                    if nxt not in reachable_loc_ids:
                        reachable_loc_ids.add(nxt)
                        q.append(nxt)
        for v_loc in visited_ids:
            if v_loc in active_loc_ids:
                reachable_loc_ids.add(v_loc)
        if current_loc_id and current_loc_id in active_loc_ids:
            reachable_loc_ids.add(current_loc_id)

    for ov in deduped:
        if ov.from_location_id not in active_loc_ids or ov.to_location_id not in active_loc_ids:
            raise ValueError(
                f"Passage '{ov.from_location_id} -> {ov.to_location_id}' references an inactive or unknown location."
            )
        fwd_matches = edges_by_dir.get((ov.from_location_id, ov.to_location_id), [])
        rev_matches = (
            edges_by_dir.get((ov.to_location_id, ov.from_location_id), [])
            if ov.bidirectional
            else []
        )
        matched = [*fwd_matches, *rev_matches]
        if not matched:
            raise ValueError(
                f"Passage '{ov.from_location_id} -> {ov.to_location_id}' does not match an active map link."
            )
        if not unlock_lore:
            if (
                ov.from_location_id not in reachable_loc_ids
                or ov.to_location_id not in reachable_loc_ids
            ):
                raise DomainForbiddenError(
                    "Secret passages require GM Mode or in-play discovery first."
                )
            visible_found = False
            for idx_dir, dir_list in ((ov.from_location_id, fwd_matches), (ov.to_location_id, rev_matches)):
                other_dir = ov.to_location_id if idx_dir == ov.from_location_id else ov.from_location_id
                for eid, is_secret in dir_list:
                    if not is_secret or is_edge_revealed(eid, idx_dir, other_dir, revealed_ids, revealed_pairs):
                        visible_found = True
                    else:
                        raise DomainForbiddenError(
                            "Secret passages require GM Mode or in-play discovery first."
                        )
            if not visible_found:
                raise DomainForbiddenError(
                    "Secret passages require GM Mode or in-play discovery first."
                )
    return deduped


def write_player_bypass_links_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn_id: str,
    persona_snapshot: PersonaRecord | None,
    bypass_blocked_links: list[MovementLinkOverride],
) -> None:
    """Persist `player_bypass_blocked_links_json` onto `persona_turn_states` keeping sibling fields intact."""
    clean_links = _dedupe_schema_link_overrides(bypass_blocked_links)[:64]
    bypass_json = json.dumps([ov.model_dump() for ov in clean_links])

    pts_row = conn.execute(
        """
        SELECT equipped_json, inventory_json, physical_stance, physical_context
        FROM persona_turn_states
        WHERE turn_id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()
    if pts_row:
        conn.execute(
            "UPDATE persona_turn_states SET player_bypass_blocked_links_json = ? WHERE turn_id = ?",
            (bypass_json, leaf_turn_id),
        )
    else:
        seed_eq = [PersonaItemInstance.model_validate(it).model_dump() for it in (persona_snapshot.equipped if persona_snapshot else [])]
        seed_inv = [PersonaItemInstance.model_validate(it).model_dump() for it in (persona_snapshot.inventory if persona_snapshot else [])]
        conn.execute(
            """
            INSERT INTO persona_turn_states (
                turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                player_bypass_blocked_links_json
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                leaf_turn_id,
                json.dumps(seed_eq),
                json.dumps(seed_inv),
                normalize_physical_stance("unspecified"),
                sanitize_physical_context(""),
                bypass_json,
            ),
        )

    camp_row = conn.execute(
        """
        SELECT COALESCE(c.active_pov_actor_id, c.persona_character_id) AS pov_id
        FROM turn_nodes tn
        JOIN campaigns c ON c.id = tn.campaign_id
        WHERE tn.id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()
    pov_id = str(camp_row["pov_id"]).strip() if camp_row and camp_row["pov_id"] else None
    if pov_id:
        conn.execute(
            "UPDATE character_states SET bypass_blocked_links_json = ? WHERE turn_id = ? AND character_id = ?",
            (bypass_json, leaf_turn_id, pov_id),
        )


def mutate_player_bypass_links_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn_id: str,
    persona_snapshot: PersonaRecord | None,
    from_location_id: str,
    to_location_id: str,
    bidirectional: bool,
    grant: bool,
) -> None:
    """Grant or revoke a standing `player_bypass_blocked_links` override atomically."""
    pts_row = conn.execute(
        "SELECT player_bypass_blocked_links_json FROM persona_turn_states WHERE turn_id = ?",
        (leaf_turn_id,),
    ).fetchone()
    existing: list[MovementLinkOverride] = []
    if pts_row and pts_row["player_bypass_blocked_links_json"]:
        try:
            raw_list = json.loads(pts_row["player_bypass_blocked_links_json"] or "[]")
            if isinstance(raw_list, list):
                existing = [MovementLinkOverride.model_validate(x) for x in raw_list]
        except Exception:
            existing = []
    if grant:
        next_links = _dedupe_schema_link_overrides(
            [
                *existing,
                MovementLinkOverride(
                    from_location_id=from_location_id,
                    to_location_id=to_location_id,
                    bidirectional=bidirectional,
                ),
            ]
        )[:64]
    else:
        next_links = _dedupe_schema_link_overrides(
            _remove_link_override(existing, from_location_id, to_location_id, bidirectional)
        )
    write_player_bypass_links_conn(
        conn,
        leaf_turn_id=leaf_turn_id,
        persona_snapshot=persona_snapshot,
        bypass_blocked_links=next_links,
    )


def update_edge_block_overrides_dict(
    overrides: dict[str, bool],
    *,
    from_location_id: str,
    to_location_id: str,
    base_is_blocked: bool,
    override_value: bool | None,
) -> dict[str, bool]:
    """Mutate a copy/in-place dict of `edge_block_overrides` for one directed edge."""
    key = directed_edge_key(from_location_id, to_location_id)
    if override_value is None or bool(override_value) == bool(base_is_blocked):
        overrides.pop(key, None)
    else:
        overrides[key] = bool(override_value)
    return overrides


def mutate_npc_bypass_links_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn_id: str,
    actor_id: str,
    from_location_id: str,
    to_location_id: str,
    bidirectional: bool,
    grant: bool,
) -> None:
    """Grant or revoke a standing `bypass_blocked_links` override on one NPC's `movement_plan`."""
    cs_row = conn.execute(
        "SELECT movement_plan_json FROM character_states WHERE turn_id = ? AND character_id = ?",
        (leaf_turn_id, actor_id),
    ).fetchone()
    if not cs_row:
        raise ValueError(f"Character '{actor_id}' has no state at active turn '{leaf_turn_id}'.")
    raw_plan = cs_row["movement_plan_json"]
    plan = (
        MovementPlan.model_validate(json.loads(raw_plan))
        if raw_plan
        else MovementPlan()
    )
    existing = list(plan.bypass_blocked_links)
    if grant:
        override = MovementLinkOverride(
            from_location_id=from_location_id,
            to_location_id=to_location_id,
            bidirectional=bidirectional,
        )
        next_links = _dedupe_schema_link_overrides([*existing, override])[:64]
    else:
        next_links = _dedupe_schema_link_overrides(
            _remove_link_override(existing, from_location_id, to_location_id, bidirectional)
        )
    next_plan = plan.model_copy(update={"bypass_blocked_links": next_links})
    conn.execute(
        """
        UPDATE character_states
        SET movement_plan_json = ?,
            bypass_blocked_links_json = ?
        WHERE turn_id = ? AND character_id = ?
        """,
        (
            next_plan.model_dump_json(),
            json.dumps([ov.model_dump() for ov in next_links]),
            leaf_turn_id,
            actor_id,
        ),
    )


def _remove_link_override(
    existing: list[MovementLinkOverride],
    from_location_id: str,
    to_location_id: str,
    bidirectional: bool,
) -> list[MovementLinkOverride]:
    kept: list[MovementLinkOverride] = []
    for ov in existing:
        fwd = ov.from_location_id == from_location_id and ov.to_location_id == to_location_id
        rev = ov.from_location_id == to_location_id and ov.to_location_id == from_location_id
        if fwd and (bidirectional or not ov.bidirectional):
            continue
        if fwd and not bidirectional and ov.bidirectional:
            kept.append(
                MovementLinkOverride(
                    from_location_id=to_location_id,
                    to_location_id=from_location_id,
                    bidirectional=False,
                )
            )
            continue
        if rev and ov.bidirectional and not bidirectional:
            kept.append(
                MovementLinkOverride(
                    from_location_id=to_location_id,
                    to_location_id=from_location_id,
                    bidirectional=False,
                )
            )
            continue
        if rev and bidirectional:
            continue
        kept.append(ov)
    return kept


def mutate_actor_item_unlock_links_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn_id: str,
    actor_id: str,
    item_id: str,
    from_location_id: str,
    to_location_id: str,
    bidirectional: bool,
    bind: bool,
    persona_snapshot: PersonaRecord | None = None,
) -> None:
    """Bind or unbind a directed/bidirectional `unlocks_links` entry on a held player or NPC item."""
    ov = MovementLinkOverride(
        from_location_id=from_location_id,
        to_location_id=to_location_id,
        bidirectional=bidirectional,
    )
    camp_row_check = conn.execute(
        """
        SELECT c.persona_character_id
        FROM turn_nodes tn
        JOIN campaigns c ON c.id = tn.campaign_id
        WHERE tn.id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()
    p_char_id = (
        str(camp_row_check["persona_character_id"]).strip()
        if camp_row_check and camp_row_check["persona_character_id"]
        else None
    )
    if actor_id in (USER_PARTY_MEMBER_ID, "player") or (p_char_id and actor_id == p_char_id):
        pts_row = conn.execute(
            """
            SELECT equipped_json, inventory_json, physical_stance, physical_context,
                   player_bypass_blocked_links_json
            FROM persona_turn_states WHERE turn_id = ?
            """,
            (leaf_turn_id,),
        ).fetchone()
        if pts_row:
            eq = [PersonaItemInstance.model_validate(x) for x in json.loads(pts_row["equipped_json"] or "[]")]
            inv = [PersonaItemInstance.model_validate(x) for x in json.loads(pts_row["inventory_json"] or "[]")]
            stance = normalize_physical_stance(pts_row["physical_stance"])
            pctx = sanitize_physical_context(pts_row["physical_context"])
            pb_raw = pts_row["player_bypass_blocked_links_json"] or "[]"
        else:
            eq = [PersonaItemInstance.model_validate(x) for x in (persona_snapshot.equipped if persona_snapshot else [])]
            inv = [PersonaItemInstance.model_validate(x) for x in (persona_snapshot.inventory if persona_snapshot else [])]
            stance = normalize_physical_stance("unspecified")
            pctx = sanitize_physical_context("")
            pb_raw = "[]"
        found = False
        for bucket in (eq, inv):
            for idx, it in enumerate(bucket):
                if it.id == item_id:
                    next_links = (
                        _dedupe_schema_link_overrides([*it.unlocks_links, ov])[:32]
                        if bind
                        else _dedupe_schema_link_overrides(
                            _remove_link_override(list(it.unlocks_links), from_location_id, to_location_id, bidirectional)
                        )
                    )
                    bucket[idx] = it.model_copy(update={"unlocks_links": next_links})
                    found = True
                    break
            if found:
                break
        if not found:
            raise ValueError(f"Item '{item_id}' not found in player inventory.")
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
                json.dumps([x.model_dump() for x in eq]),
                json.dumps([x.model_dump() for x in inv]),
                stance,
                pctx,
                pb_raw,
            ),
        )
        if p_char_id:
            conn.execute(
                "UPDATE character_states SET equipped_json = ?, inventory_json = ? WHERE turn_id = ? AND character_id = ?",
                (
                    json.dumps([x.model_dump() for x in eq]),
                    json.dumps([x.model_dump() for x in inv]),
                    leaf_turn_id,
                    p_char_id,
                ),
            )
        return

    cs_row = conn.execute(
        "SELECT equipped_json, inventory_json FROM character_states WHERE turn_id = ? AND character_id = ?",
        (leaf_turn_id, actor_id),
    ).fetchone()
    if not cs_row:
        raise ValueError(f"Character '{actor_id}' has no state at active turn '{leaf_turn_id}'.")
    eq_c: list[ItemInstance] = coerce_item_list(
        json.loads(cs_row["equipped_json"] or "[]"), default_is_secret=False
    )
    inv_c: list[ItemInstance] = coerce_item_list(
        json.loads(cs_row["inventory_json"] or "[]"), default_is_secret=True
    )
    found_c = False
    for bucket in (eq_c, inv_c):
        for idx, it in enumerate(bucket):
            if it.id == item_id:
                next_links = (
                    _dedupe_schema_link_overrides([*it.unlocks_links, ov])[:32]
                    if bind
                    else _dedupe_schema_link_overrides(
                        _remove_link_override(list(it.unlocks_links), from_location_id, to_location_id, bidirectional)
                    )
                )
                bucket[idx] = it.model_copy(update={"unlocks_links": next_links})
                found_c = True
                break
        if found_c:
            break
    if not found_c:
        raise ValueError(f"Item '{item_id}' not found on character '{actor_id}'.")
    conn.execute(
        "UPDATE character_states SET equipped_json = ?, inventory_json = ? WHERE turn_id = ? AND character_id = ?",
        (dump_items_json(eq_c), dump_items_json(inv_c), leaf_turn_id, actor_id),
    )
