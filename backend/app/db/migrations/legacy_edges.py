"""Legacy `location_edges` schema rebuilds and compass-direction backfills."""

from __future__ import annotations

import sqlite3

from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    WALKING_METERS_PER_MINUTE,
    normalize_compass_direction,
    pick_available_compass_direction,
)


def migrate_location_edges_to_distance_meters(conn: sqlite3.Connection) -> None:
    """Idempotently migrate legacy `location_edges.travel_minutes` (* 70) to `distance_meters`."""
    edge_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(location_edges)").fetchall()
    }
    if not edge_cols or ("distance_meters" in edge_cols and "travel_minutes" not in edge_cols):
        return

    has_distance = "distance_meters" in edge_cols
    has_minutes = "travel_minutes" in edge_cols
    if has_distance and has_minutes:
        distance_expr = (
            f"MAX(1, COALESCE(distance_meters, COALESCE(travel_minutes, 1) * {WALKING_METERS_PER_MINUTE}))"
        )
    elif has_distance:
        distance_expr = f"MAX(1, COALESCE(distance_meters, {DEFAULT_FALLBACK_DISTANCE_METERS}))"
    elif has_minutes:
        distance_expr = (
            f"MAX(1, COALESCE(travel_minutes, 1) * {WALKING_METERS_PER_MINUTE})"
        )
    else:
        distance_expr = str(DEFAULT_FALLBACK_DISTANCE_METERS)

    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute("DROP TABLE IF EXISTS location_edges_migrated;")
        conn.execute(
            f"""
            CREATE TABLE location_edges_migrated (
                id TEXT PRIMARY KEY,
                world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
                from_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
                to_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
                direction_label TEXT NOT NULL,
                compass_direction TEXT NULL,
                distance_meters INTEGER NOT NULL DEFAULT {DEFAULT_FALLBACK_DISTANCE_METERS},
                is_locked_or_hidden INTEGER NOT NULL DEFAULT 0,
                created_at_turn_id TEXT NULL,
                superseded_at_turn_id TEXT NULL
            );
            """
        )
        conn.execute(
            f"""
            INSERT INTO location_edges_migrated (
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction, distance_meters,
                is_locked_or_hidden, created_at_turn_id, superseded_at_turn_id
            )
            SELECT
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction, {distance_expr},
                COALESCE(is_locked_or_hidden, 0), created_at_turn_id, superseded_at_turn_id
            FROM location_edges;
            """
        )
        conn.execute("DROP TABLE location_edges;")
        conn.execute("ALTER TABLE location_edges_migrated RENAME TO location_edges;")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_location_edges_from ON location_edges(from_location_id);"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def _build_first_class_link_select_exprs(edge_cols: set[str]) -> dict[str, str]:
    has_legacy_lock = "is_locked_or_hidden" in edge_cols
    has_blocked = "is_blocked" in edge_cols
    if has_blocked and has_legacy_lock:
        blocked_expr = "COALESCE(is_blocked, COALESCE(is_locked_or_hidden, 0))"
    elif has_blocked:
        blocked_expr = "COALESCE(is_blocked, 0)"
    elif has_legacy_lock:
        blocked_expr = "COALESCE(is_locked_or_hidden, 0)"
    else:
        blocked_expr = "0"

    return {
        "speed_expr": (
            f"COALESCE(speed_modifier, {DEFAULT_EDGE_SPEED_MODIFIER})"
            if "speed_modifier" in edge_cols
            else str(DEFAULT_EDGE_SPEED_MODIFIER)
        ),
        "mode_expr": "travel_mode" if "travel_mode" in edge_cols else "NULL",
        "obstacles_expr": (
            "COALESCE(obstacles_json, '[]')" if "obstacles_json" in edge_cols else "'[]'"
        ),
        "blocked_expr": blocked_expr,
        "secret_expr": "COALESCE(is_secret, 0)" if "is_secret" in edge_cols else "0",
        "distance_mode_expr": (
            "CASE WHEN distance_mode IN ('flexible', 'locked', 'non_euclidean') "
            "THEN distance_mode ELSE 'flexible' END"
            if "distance_mode" in edge_cols
            else "'flexible'"
        ),
        "is_vertical_expr": (
            "COALESCE(is_vertical, 0)" if "is_vertical" in edge_cols else "0"
        ),
    }


def migrate_location_edges_to_first_class_links(conn: sqlite3.Connection) -> None:
    """Idempotently replace legacy `is_locked_or_hidden` with speed/mode/obstacles/blocked/secret columns."""
    edge_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(location_edges)").fetchall()
    }
    required_cols = {
        "speed_modifier",
        "travel_mode",
        "obstacles_json",
        "is_blocked",
        "is_secret",
    }
    if not edge_cols or (required_cols <= edge_cols and "is_locked_or_hidden" not in edge_cols):
        return

    exprs = _build_first_class_link_select_exprs(edge_cols)
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute("DROP TABLE IF EXISTS location_edges_migrated;")
        conn.execute(
            f"""
            CREATE TABLE location_edges_migrated (
                id TEXT PRIMARY KEY,
                world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
                from_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
                to_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
                direction_label TEXT NOT NULL,
                compass_direction TEXT NULL,
                distance_meters INTEGER NOT NULL DEFAULT {DEFAULT_FALLBACK_DISTANCE_METERS},
                speed_modifier REAL NOT NULL DEFAULT {DEFAULT_EDGE_SPEED_MODIFIER},
                travel_mode TEXT NULL,
                obstacles_json TEXT NOT NULL DEFAULT '[]',
                is_blocked INTEGER NOT NULL DEFAULT 0,
                is_secret INTEGER NOT NULL DEFAULT 0,
                distance_mode TEXT NOT NULL DEFAULT 'flexible' CHECK(distance_mode IN ('flexible', 'locked', 'non_euclidean')),
                is_vertical INTEGER NOT NULL DEFAULT 0 CHECK(is_vertical IN (0, 1)),
                created_at_turn_id TEXT NULL,
                superseded_at_turn_id TEXT NULL
            );
            """
        )
        conn.execute(
            f"""
            INSERT INTO location_edges_migrated (
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction, distance_meters,
                speed_modifier, travel_mode, obstacles_json,
                is_blocked, is_secret, distance_mode, is_vertical,
                created_at_turn_id, superseded_at_turn_id
            )
            SELECT
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction,
                MAX(1, COALESCE(distance_meters, {DEFAULT_FALLBACK_DISTANCE_METERS})),
                {exprs['speed_expr']}, {exprs['mode_expr']}, {exprs['obstacles_expr']},
                {exprs['blocked_expr']}, {exprs['secret_expr']}, {exprs['distance_mode_expr']},
                {exprs['is_vertical_expr']}, created_at_turn_id, superseded_at_turn_id
            FROM location_edges;
            """
        )
        conn.execute("DROP TABLE location_edges;")
        conn.execute("ALTER TABLE location_edges_migrated RENAME TO location_edges;")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_location_edges_from ON location_edges(from_location_id);"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def _ensure_post_rebuild_edge_columns(conn: sqlite3.Connection) -> None:
    edge_cols_after = {
        r["name"] for r in conn.execute("PRAGMA table_info(location_edges)").fetchall()
    }
    if "distance_mode" not in edge_cols_after:
        conn.execute(
            "ALTER TABLE location_edges ADD COLUMN distance_mode TEXT NOT NULL DEFAULT 'flexible' "
            "CHECK(distance_mode IN ('flexible', 'locked', 'non_euclidean'))"
        )
    if "is_vertical" not in edge_cols_after:
        conn.execute(
            "ALTER TABLE location_edges ADD COLUMN is_vertical INTEGER NOT NULL DEFAULT 0 "
            "CHECK(is_vertical IN (0, 1))"
        )


def backfill_edge_compass_directions(conn: sqlite3.Connection) -> None:
    """Assign collision-free compass directions to pre-existing edges missing one."""
    missing_dir_edges = conn.execute(
        "SELECT id, from_location_id, direction_label FROM location_edges WHERE compass_direction IS NULL"
    ).fetchall()
    if not missing_dir_edges:
        return
    occupied_by_from: dict[str, set[str]] = {}
    existing_dir_edges = conn.execute(
        "SELECT from_location_id, compass_direction FROM location_edges WHERE compass_direction IS NOT NULL"
    ).fetchall()
    for er in existing_dir_edges:
        occupied_by_from.setdefault(er["from_location_id"], set()).add(er["compass_direction"])
    for er in missing_dir_edges:
        f_id = er["from_location_id"]
        occ = occupied_by_from.setdefault(f_id, set())
        inferred = normalize_compass_direction(None, er["direction_label"])
        assigned = pick_available_compass_direction(inferred, occ)
        occ.add(assigned)
        conn.execute(
            "UPDATE location_edges SET compass_direction = ? WHERE id = ?",
            (assigned, er["id"]),
        )


def migrate_and_backfill_edges(conn: sqlite3.Connection) -> None:
    """Run all location_edges rebuilds, post-rebuild columns, and compass backfills in order."""
    migrate_location_edges_to_distance_meters(conn)
    migrate_location_edges_to_first_class_links(conn)
    _ensure_post_rebuild_edge_columns(conn)
    backfill_edge_compass_directions(conn)
