"""Add event_timestamp to lore_nodes and backfill legacy Major Event titles/records."""

from __future__ import annotations

import json
import sqlite3
import uuid

from app.db.migrations.registry import MigrationContext, MigrationSpec
from app.db.repos.base import format_lore_vector_fields
from app.schemas.world import (
    extract_lore_date_label,
    normalize_and_validate_entity_tags,
    normalize_lore_event_timestamp,
    strip_legacy_major_event_date_prefix,
)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
    )


def _resolve_backfill_timestamp(
    stripped_prefix: str | None,
    turn_timestamp: str | None,
    fallback_date_label: str | None = None,
) -> str | None:
    """Prefer full turn world_timestamp when it matches the stripped date prefix."""
    clean_turn_ts = normalize_lore_event_timestamp(turn_timestamp, strict=False)
    clean_prefix = normalize_lore_event_timestamp(stripped_prefix, strict=False)
    clean_fallback = normalize_lore_event_timestamp(fallback_date_label, strict=False)
    candidate_label = extract_lore_date_label(clean_prefix or clean_fallback)
    if clean_turn_ts:
        if not candidate_label or extract_lore_date_label(clean_turn_ts).lower() == candidate_label.lower():
            return clean_turn_ts
    return clean_prefix or clean_fallback


def _backfill_major_event_lore_rows(
    conn: sqlite3.Connection,
    *,
    snapshot_ts_by_turn: dict[str, str],
    turn_me_date_by_turn: dict[str, str],
    loc_names_by_id: dict[str, str],
    has_vec: bool,
) -> None:
    rows = conn.execute(
        """
        SELECT id, location_id, container_id, created_at_turn_id, title, category,
               entity_tags_json, event_timestamp
        FROM lore_nodes
        WHERE is_major_event = 1
        """
    ).fetchall()
    for row in rows:
        turn_id = row["created_at_turn_id"]
        known_date = turn_me_date_by_turn.get(turn_id, "") if turn_id else ""
        stripped_prefix, clean_title = strip_legacy_major_event_date_prefix(
            row["title"] or "",
            known_date_label=known_date,
        )
        turn_ts = snapshot_ts_by_turn.get(turn_id) if turn_id else None
        existing_ts = normalize_lore_event_timestamp(row["event_timestamp"], strict=False)
        next_ts = existing_ts or _resolve_backfill_timestamp(
            stripped_prefix, turn_ts, known_date or None
        )
        next_title = (clean_title or row["title"] or "Major World Event")[:120]
        if next_title != row["title"] or next_ts != row["event_timestamp"]:
            conn.execute(
                "UPDATE lore_nodes SET title = ?, event_timestamp = ? WHERE id = ?",
                (next_title, next_ts, row["id"]),
            )
        if has_vec:
            loc_id = row["location_id"]
            scope_kind = "location" if loc_id else "world"
            scope_name = loc_names_by_id.get(loc_id, "") if loc_id else ""
            try:
                parsed_tags = json.loads(row["entity_tags_json"] or "[]")
            except Exception:
                parsed_tags = []
            vec_title, _ = format_lore_vector_fields(
                scope_kind,
                scope_name,
                next_title,
                row["category"],
                next_ts,
                parsed_tags if isinstance(parsed_tags, list) else [],
            )
            conn.execute(
                "UPDATE vector_entries SET title = ? WHERE id = ?",
                (vec_title, row["id"]),
            )


def _backfill_turn_major_events(
    conn: sqlite3.Connection,
    *,
    snapshot_ts_by_turn: dict[str, str],
    loc_names_by_id: dict[str, str],
    valid_world_by_campaign: dict[str, str],
) -> None:
    if not _table_exists(conn, "turn_nodes"):
        return
    turn_rows = conn.execute(
        """
        SELECT id, campaign_id, post_turn_json
        FROM turn_nodes
        WHERE post_turn_json IS NOT NULL
        """
    ).fetchall()
    existing_loc_lore_by_turn: dict[tuple[str, str], str] = {
        (str(r["created_at_turn_id"]), str(r["location_id"])): str(r["id"])
        for r in conn.execute(
            """
            SELECT id, created_at_turn_id, location_id
            FROM lore_nodes
            WHERE is_major_event = 1 AND created_at_turn_id IS NOT NULL AND location_id IS NOT NULL
            """
        ).fetchall()
    }
    taken_lore_ids = {str(r["id"]) for r in conn.execute("SELECT id FROM lore_nodes").fetchall()}

    for tr in turn_rows:
        raw_pt = tr["post_turn_json"]
        if not raw_pt:
            continue
        try:
            post_turn = json.loads(raw_pt)
        except Exception:
            continue
        if not isinstance(post_turn, dict):
            continue
        me = post_turn.get("major_event")
        if not isinstance(me, dict) or me.get("deleted"):
            continue

        turn_id = str(tr["id"])
        campaign_id = str(tr["campaign_id"])
        date_label = str(me.get("date_label") or "").strip()
        stripped_prefix, clean_title = strip_legacy_major_event_date_prefix(
            str(me.get("title") or ""),
            known_date_label=date_label,
        )
        changed = False
        if stripped_prefix and clean_title and clean_title != me.get("title"):
            me["title"] = clean_title[:120]
            changed = True

        if me.get("scope") == "location" and not me.get("lore_node_id"):
            loc_id = me.get("location_id")
            world_id = valid_world_by_campaign.get(campaign_id)
            if loc_id and loc_id in loc_names_by_id and world_id:
                existing_id = existing_loc_lore_by_turn.get((turn_id, str(loc_id)))
                if existing_id:
                    me["lore_node_id"] = existing_id
                    changed = True
                else:
                    new_lore_id = f"lore_evt_{uuid.uuid4().hex[:10]}"
                    while new_lore_id in taken_lore_ids:
                        new_lore_id = f"lore_evt_{uuid.uuid4().hex[:10]}"
                    taken_lore_ids.add(new_lore_id)
                    ev_title = (str(me.get("title") or "Location Event").strip())[:120]
                    ev_summary = (str(me.get("summary") or ev_title).strip())[:2000]
                    raw_kws = me.get("keywords")
                    clean_tags = normalize_and_validate_entity_tags(
                        raw_kws if isinstance(raw_kws, list) else [],
                        strict=False,
                        fallback_title=ev_title,
                        fallback_content=ev_summary,
                    )
                    ev_ts = _resolve_backfill_timestamp(
                        stripped_prefix,
                        snapshot_ts_by_turn.get(turn_id),
                        date_label or None,
                    )
                    conn.execute(
                        """
                        INSERT INTO lore_nodes (
                            id, world_id, location_id, container_id, campaign_id,
                            created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                            title, category, content, entity_tags_json
                        )
                        VALUES (?, ?, ?, NULL, ?, ?, NULL, 1, ?, ?, 'history', ?, ?)
                        """,
                        (
                            new_lore_id,
                            world_id,
                            str(loc_id),
                            campaign_id,
                            turn_id,
                            ev_ts,
                            ev_title,
                            ev_summary,
                            json.dumps(clean_tags),
                        ),
                    )
                    me["lore_node_id"] = new_lore_id
                    changed = True

        if changed:
            post_turn["major_event"] = me
            conn.execute(
                "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
                (json.dumps(post_turn), turn_id),
            )


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    if not _table_exists(conn, "lore_nodes"):
        return

    cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(lore_nodes)").fetchall()
    }
    if "event_timestamp" not in cols:
        conn.execute(
            "ALTER TABLE lore_nodes ADD COLUMN event_timestamp TEXT NULL "
            "CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)"
        )

    conn.execute(
        "UPDATE lore_nodes SET event_timestamp = NULL, is_major_event = 0 "
        "WHERE category != 'history' AND (event_timestamp IS NOT NULL OR is_major_event != 0)"
    )
    conn.execute(
        "UPDATE lore_nodes SET is_major_event = 0 "
        "WHERE container_id IS NOT NULL AND is_major_event != 0"
    )

    snapshot_ts_by_turn: dict[str, str] = {}
    if _table_exists(conn, "world_state_snapshots"):
        for r in conn.execute("SELECT turn_id, world_timestamp FROM world_state_snapshots").fetchall():
            if r["turn_id"] and r["world_timestamp"]:
                snapshot_ts_by_turn[str(r["turn_id"])] = str(r["world_timestamp"])

    turn_me_date_by_turn: dict[str, str] = {}
    if _table_exists(conn, "turn_nodes"):
        for r in conn.execute(
            "SELECT id, post_turn_json FROM turn_nodes WHERE post_turn_json IS NOT NULL"
        ).fetchall():
            try:
                pt = json.loads(r["post_turn_json"] or "{}")
            except Exception:
                continue
            me = pt.get("major_event") if isinstance(pt, dict) else None
            if isinstance(me, dict) and me.get("date_label"):
                turn_me_date_by_turn[str(r["id"])] = str(me["date_label"])

    loc_names_by_id: dict[str, str] = {}
    if _table_exists(conn, "location_nodes"):
        for r in conn.execute("SELECT id, name FROM location_nodes").fetchall():
            loc_names_by_id[str(r["id"])] = str(r["name"])

    valid_world_by_campaign: dict[str, str] = {}
    if _table_exists(conn, "campaigns"):
        for r in conn.execute("SELECT id, world_id FROM campaigns").fetchall():
            valid_world_by_campaign[str(r["id"])] = str(r["world_id"])

    has_vec = _table_exists(conn, "vector_entries")
    _backfill_major_event_lore_rows(
        conn,
        snapshot_ts_by_turn=snapshot_ts_by_turn,
        turn_me_date_by_turn=turn_me_date_by_turn,
        loc_names_by_id=loc_names_by_id,
        has_vec=has_vec,
    )
    _backfill_turn_major_events(
        conn,
        snapshot_ts_by_turn=snapshot_ts_by_turn,
        loc_names_by_id=loc_names_by_id,
        valid_world_by_campaign=valid_world_by_campaign,
    )


MIGRATION = MigrationSpec(
    version="0003_lore_event_timestamp",
    name="Add event_timestamp to lore_nodes and backfill legacy Major Events",
    up=_up,
    transactional=True,
)
