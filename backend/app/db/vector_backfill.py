"""Idempotent async vector backfill helpers for turn_verbatim and legacy location Major Events."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
import json
import logging
import sqlite3

import numpy as np

from app.db.turn_verbatim import (
    collect_missing_turn_verbatim_rows,
    collect_turn_verbatim_rows_for_turn_ids,
    extract_turn_id_from_vector_entry_id,
)
from app.db.vector_math import combine_entry_text, format_lore_vector_fields
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

ResolveEmbeddingsFn = Callable[..., Awaitable[tuple[list[np.ndarray], str]]]


@dataclass(frozen=True)
class LocationMajorEventVectorSpec:
    """Normalized location Major Event row queued for missing vector_entries backfill."""

    entry_id: str
    world_id: str
    location_id: str
    campaign_id: str | None
    anchor_turn_id: str | None
    title: str
    content: str
    keywords: list[str]
    superseded_at_turn_ids: tuple[str, ...] = ()


def collect_missing_location_major_event_lore_rows(
    conn: sqlite3.Connection,
) -> list[LocationMajorEventVectorSpec]:
    """Collect location Major Event lore_nodes lacking corresponding vector_entries rows."""
    tombstones_by_lore: dict[str, set[str]] = {}
    has_tombstones = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'campaign_lore_tombstones'"
    ).fetchone()
    if has_tombstones:
        for trow in conn.execute(
            "SELECT lore_id, turn_id FROM campaign_lore_tombstones"
        ).fetchall():
            lid = str(trow["lore_id"] or "")
            tid = str(trow["turn_id"] or "")
            if lid and tid:
                tombstones_by_lore.setdefault(lid, set()).add(tid)

    rows = conn.execute(
        """
        SELECT ln.id, ln.world_id, ln.location_id, ln.campaign_id, ln.created_at_turn_id,
               ln.title, ln.category, ln.content, ln.entity_tags_json, ln.event_timestamp,
               loc.name AS location_name
        FROM lore_nodes ln
        LEFT JOIN location_nodes loc ON loc.id = ln.location_id
        WHERE ln.is_major_event = 1
          AND ln.location_id IS NOT NULL
          AND ln.category != 'secret'
          AND NOT EXISTS (
              SELECT 1 FROM vector_entries v
              WHERE v.id = ln.id OR v.id = ('lore_' || ln.id)
          )
        ORDER BY ln.id ASC
        """
    ).fetchall()

    specs: list[LocationMajorEventVectorSpec] = []
    for row in rows:
        try:
            raw_tags = json.loads(row["entity_tags_json"] or "[]")
        except Exception:
            raw_tags = []
        tags = [str(t) for t in raw_tags if isinstance(t, str)] if isinstance(raw_tags, list) else []
        vec_title, vec_keywords = format_lore_vector_fields(
            "location",
            str(row["location_name"] or ""),
            str(row["title"] or "Location Event"),
            str(row["category"] or "history"),
            row["event_timestamp"],
            tags,
        )
        entry_id = str(row["id"])
        specs.append(
            LocationMajorEventVectorSpec(
                entry_id=entry_id,
                world_id=str(row["world_id"]),
                location_id=str(row["location_id"]),
                campaign_id=str(row["campaign_id"]) if row["campaign_id"] else None,
                anchor_turn_id=str(row["created_at_turn_id"]) if row["created_at_turn_id"] else None,
                title=vec_title,
                content=str(row["content"] or ""),
                keywords=vec_keywords,
                superseded_at_turn_ids=tuple(sorted(tombstones_by_lore.get(entry_id, ()))),
            )
        )
    return specs


async def backfill_missing_turn_verbatim_entries(
    connect_fn: Callable[[], sqlite3.Connection],
    resolve_embeddings_fn: ResolveEmbeddingsFn,
    *,
    campaign_id: str | None = None,
    batch_size: int = 8,
    embed_batch: Callable[[Sequence[str]], Awaitable[tuple[list[np.ndarray], str]]] | None = None,
) -> int:
    """Index committed non-arrival turns missing turn_verbatim entries in batches."""
    conn = connect_fn()
    try:
        try:
            missing = collect_missing_turn_verbatim_rows(conn, campaign_id=campaign_id)
        except sqlite3.OperationalError:
            return 0
    finally:
        conn.close()

    if not missing:
        return 0

    inserted = 0
    step = max(1, batch_size)
    for start in range(0, len(missing), step):
        batch = missing[start : start + step]
        texts = [
            combine_entry_text(spec.title, spec.content, spec.keywords)
            for _cid, _wid, spec in batch
        ]
        if embed_batch is not None:
            vecs, actual_fp = await embed_batch(texts)
        else:
            vecs, actual_fp = await resolve_embeddings_fn(texts, is_query=False)
        write = connect_fn()
        try:
            for (tv_cid, tv_wid, spec), vec in zip(batch, vecs, strict=True):
                cur = write.execute(
                    """
                    INSERT OR IGNORE INTO vector_entries (
                        id, source_type, world_id, character_id, campaign_id,
                        anchor_turn_id, title, content, keywords_json,
                        embedding_blob, embedding_fingerprint
                    )
                    VALUES (?, 'turn_verbatim', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        spec.entry_id,
                        tv_wid,
                        spec.character_id,
                        tv_cid,
                        spec.anchor_turn_id,
                        spec.title,
                        spec.content,
                        json.dumps(spec.keywords),
                        np.asarray(vec, dtype=np.float32).tobytes(),
                        actual_fp,
                    ),
                )
                inserted += int(cur.rowcount or 0)
            write.commit()
        finally:
            write.close()
        await asyncio.sleep(0.05)
    return inserted


async def backfill_missing_location_major_event_vectors(
    connect_fn: Callable[[], sqlite3.Connection],
    resolve_embeddings_fn: ResolveEmbeddingsFn,
    *,
    batch_size: int = 8,
    embed_batch: Callable[[Sequence[str]], Awaitable[tuple[list[np.ndarray], str]]] | None = None,
) -> int:
    """Index location Major Event lore_nodes lacking vector_entries rows in batches."""
    conn = connect_fn()
    try:
        try:
            missing = collect_missing_location_major_event_lore_rows(conn)
        except sqlite3.OperationalError:
            return 0
    finally:
        conn.close()

    if not missing:
        return 0

    inserted = 0
    step = max(1, batch_size)
    for start in range(0, len(missing), step):
        batch = missing[start : start + step]
        texts = [combine_entry_text(spec.title, spec.content, spec.keywords) for spec in batch]
        if embed_batch is not None:
            vecs, actual_fp = await embed_batch(texts)
        else:
            vecs, actual_fp = await resolve_embeddings_fn(texts, is_query=False)
        write = connect_fn()
        try:
            for spec, vec in zip(batch, vecs, strict=True):
                cur = write.execute(
                    """
                    INSERT OR IGNORE INTO vector_entries (
                        id, source_type, world_id, location_id, container_id, character_id,
                        campaign_id, anchor_turn_id, superseded_at_turn_ids_json,
                        title, content, keywords_json,
                        embedding_blob, embedding_fingerprint
                    )
                    VALUES (?, 'location_lore', ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        spec.entry_id,
                        spec.world_id,
                        spec.location_id,
                        spec.campaign_id,
                        spec.anchor_turn_id,
                        json.dumps(list(spec.superseded_at_turn_ids))
                        if spec.superseded_at_turn_ids
                        else None,
                        spec.title,
                        spec.content,
                        json.dumps(spec.keywords),
                        np.asarray(vec, dtype=np.float32).tobytes(),
                        actual_fp,
                    ),
                )
                inserted += int(cur.rowcount or 0)
            write.commit()
        finally:
            write.close()
        await asyncio.sleep(0.05)
    return inserted


async def reindex_turn_verbatim_entries(
    connect_fn: Callable[[], sqlite3.Connection],
    resolve_embeddings_fn: ResolveEmbeddingsFn,
    *,
    campaign_id: str,
    turn_ids: Sequence[str],
    batch_size: int = 8,
    embed_batch: Callable[[Sequence[str]], Awaitable[tuple[list[np.ndarray], str]]] | None = None,
) -> bool:
    """Rebuild and re-embed turn_verbatim rows atomically for modified turn IDs.

    Returns False (without deleting existing rows) if embedding fails so the committed
    SQLite prose edit stays intact.
    """
    deduped = list(dict.fromkeys(str(tid) for tid in turn_ids if tid))
    if not deduped:
        return True
    turn_id_set = set(deduped)

    conn = connect_fn()
    try:
        try:
            specs = collect_turn_verbatim_rows_for_turn_ids(
                conn,
                campaign_id=campaign_id,
                turn_ids=deduped,
            )
        except sqlite3.OperationalError:
            return False
    finally:
        conn.close()

    embedded_rows: list[tuple[str, str, object, np.ndarray, str]] = []
    if specs:
        step = max(1, batch_size)
        try:
            for start in range(0, len(specs), step):
                batch = specs[start : start + step]
                texts = [
                    combine_entry_text(spec.title, spec.content, spec.keywords)
                    for _cid, _wid, spec in batch
                ]
                if embed_batch is not None:
                    vecs, actual_fp = await embed_batch(texts)
                else:
                    vecs, actual_fp = await resolve_embeddings_fn(texts, is_query=False)
                for (tv_cid, tv_wid, spec), vec in zip(batch, vecs, strict=True):
                    embedded_rows.append((tv_cid, tv_wid, spec, vec, actual_fp))
        except Exception as exc:
            logger.warning(
                "Skipping turn_verbatim re-index for campaign %s after embedding failure: %s",
                sanitize_log_value(campaign_id),
                sanitize_log_value(type(exc).__name__),
            )
            return False

    write = connect_fn()
    try:
        for start in range(0, len(deduped), 500):
            chunk = deduped[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            write.execute(
                f"""
                DELETE FROM vector_entries
                WHERE campaign_id = ?
                  AND source_type = 'turn_verbatim'
                  AND anchor_turn_id IN ({placeholders})
                """,
                (campaign_id, *chunk),
            )
        existing_rows = write.execute(
            """
            SELECT id FROM vector_entries
            WHERE campaign_id = ? AND source_type = 'turn_verbatim'
            """,
            (campaign_id,),
        ).fetchall()
        legacy_delete_ids = [
            str(r["id"])
            for r in existing_rows
            if (extract_turn_id_from_vector_entry_id(str(r["id"]), "turn_verbatim") or "")
            in turn_id_set
        ]
        for start in range(0, len(legacy_delete_ids), 500):
            chunk = legacy_delete_ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            write.execute(
                f"DELETE FROM vector_entries WHERE id IN ({placeholders})",
                chunk,
            )

        for tv_cid, tv_wid, spec, vec, actual_fp in embedded_rows:
            write.execute(
                """
                INSERT OR REPLACE INTO vector_entries (
                    id, source_type, world_id, character_id, campaign_id,
                    anchor_turn_id, title, content, keywords_json,
                    embedding_blob, embedding_fingerprint
                )
                VALUES (?, 'turn_verbatim', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    spec.entry_id,  # type: ignore[attr-defined]
                    tv_wid,
                    spec.character_id,  # type: ignore[attr-defined]
                    tv_cid,
                    spec.anchor_turn_id,  # type: ignore[attr-defined]
                    spec.title,  # type: ignore[attr-defined]
                    spec.content,  # type: ignore[attr-defined]
                    json.dumps(spec.keywords),  # type: ignore[attr-defined]
                    np.asarray(vec, dtype=np.float32).tobytes(),
                    actual_fp,
                ),
            )
        write.commit()
    finally:
        write.close()
    return True
