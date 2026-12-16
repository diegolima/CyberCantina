"""Prefix-invariant turn POV projection persistence and un-cached replay selection."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.db.repos.base import utc_now_iso
from app.errors import DomainBadRequestError
from app.schemas.pov import (
    POV_REWRITE_PROMPT_VERSION,
    PovReplayScope,
    TurnPovViewRecord,
    TurnWitnessMode,
    classify_turn_witness_mode,
    compute_pov_view_source_hash,
)
from app.schemas.turn import TurnNodeRecord


def _row_to_pov_view_record(row: sqlite3.Row) -> TurnPovViewRecord:
    raw_mode = str(row["witness_mode"] or "unwitnessed").strip()
    mode: TurnWitnessMode = (
        raw_mode if raw_mode in ("native", "witnessed", "unwitnessed") else "unwitnessed"  # type: ignore[assignment]
    )
    return TurnPovViewRecord(
        turn_id=str(row["turn_id"]),
        viewer_actor_id=str(row["viewer_actor_id"]),
        witness_mode=mode,
        pov_prose=row["pov_prose"],
        pov_action_summary=row["pov_action_summary"],
        source_hash=str(row["source_hash"]),
        prompt_version=int(row["prompt_version"] or POV_REWRITE_PROMPT_VERSION),
        model_name=row["model_name"],
        created_at=str(row["created_at"] or ""),
    )


def get_turn_pov_views_for_turns_conn(
    conn: sqlite3.Connection,
    viewer_actor_id: str | None,
    turn_ids: Sequence[str],
) -> dict[str, TurnPovViewRecord]:
    """Batch-load cached TurnPovViewRecords keyed by turn_id for a single viewer_actor_id."""
    clean_viewer = (viewer_actor_id or "").strip()
    deduped_ids = list(dict.fromkeys(str(tid) for tid in turn_ids if tid))
    if not clean_viewer or not deduped_ids:
        return {}

    out: dict[str, TurnPovViewRecord] = {}
    chunk_size = 500
    for i in range(0, len(deduped_ids), chunk_size):
        chunk = deduped_ids[i : i + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT turn_id, viewer_actor_id, witness_mode, pov_prose, pov_action_summary,
                   source_hash, prompt_version, model_name, created_at
            FROM turn_pov_views
            WHERE viewer_actor_id = ? AND turn_id IN ({placeholders})
            """,
            (clean_viewer, *chunk),
        ).fetchall()
        for r in rows:
            rec = _row_to_pov_view_record(r)
            out[rec.turn_id] = rec
    return out


def load_active_pov_views(
    connect_fn: Callable[[], sqlite3.Connection],
    campaign: Any,
    turns: Sequence[TurnNodeRecord],
) -> dict[str, TurnPovViewRecord]:
    """Load cached TurnPovViewRecords for `campaign`'s active POV viewer over `turns`."""
    eff_pov_viewer = (
        getattr(campaign, "active_pov_actor_id", None)
        or getattr(campaign, "persona_character_id", None)
        or ""
    ).strip()
    if not eff_pov_viewer or not turns:
        return {}
    conn = connect_fn()
    try:
        return get_turn_pov_views_for_turns_conn(
            conn,
            eff_pov_viewer,
            [t.id for t in turns],
        )
    finally:
        conn.close()


def get_turn_pov_views_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    viewer_actor_id: str,
    turn_ids: Sequence[str] | None = None,
) -> dict[str, TurnPovViewRecord]:
    """Load cached TurnPovViewRecords scoped to campaign_id and viewer_actor_id."""
    clean_viewer = (viewer_actor_id or "").strip()
    if not clean_viewer:
        return {}
    if turn_ids is not None:
        deduped_ids = list(dict.fromkeys(str(tid) for tid in turn_ids if tid))
        if not deduped_ids:
            return {}
        out: dict[str, TurnPovViewRecord] = {}
        chunk_size = 500
        for i in range(0, len(deduped_ids), chunk_size):
            chunk = deduped_ids[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT tpv.turn_id, tpv.viewer_actor_id, tpv.witness_mode, tpv.pov_prose,
                       tpv.pov_action_summary, tpv.source_hash, tpv.prompt_version,
                       tpv.model_name, tpv.created_at
                FROM turn_pov_views tpv
                JOIN turn_nodes tn ON tn.id = tpv.turn_id
                WHERE tn.campaign_id = ? AND tpv.viewer_actor_id = ? AND tpv.turn_id IN ({placeholders})
                """,
                (campaign_id, clean_viewer, *chunk),
            ).fetchall()
            for r in rows:
                rec = _row_to_pov_view_record(r)
                out[rec.turn_id] = rec
        return out

    rows = conn.execute(
        """
        SELECT tpv.turn_id, tpv.viewer_actor_id, tpv.witness_mode, tpv.pov_prose,
               tpv.pov_action_summary, tpv.source_hash, tpv.prompt_version,
               tpv.model_name, tpv.created_at
        FROM turn_pov_views tpv
        JOIN turn_nodes tn ON tn.id = tpv.turn_id
        WHERE tn.campaign_id = ? AND tpv.viewer_actor_id = ?
        """,
        (campaign_id, clean_viewer),
    ).fetchall()
    return {rec.turn_id: rec for rec in (_row_to_pov_view_record(r) for r in rows)}


def upsert_turn_pov_view_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    turn_id: str,
    viewer_actor_id: str,
    witness_mode: TurnWitnessMode,
    source_hash: str,
    pov_prose: str | None = None,
    pov_action_summary: str | None = None,
    prompt_version: int = POV_REWRITE_PROMPT_VERSION,
    model_name: str | None = None,
) -> TurnPovViewRecord:
    """Validate ownership/FKs and insert or replace a single `turn_pov_views` cache row."""
    if witness_mode not in ("native", "witnessed", "unwitnessed"):
        raise DomainBadRequestError(
            "witness_mode must be 'native', 'witnessed', or 'unwitnessed'."
        )
    clean_viewer = (viewer_actor_id or "").strip()
    if not clean_viewer:
        raise DomainBadRequestError("viewer_actor_id is required.")

    t_row = conn.execute(
        "SELECT id FROM turn_nodes WHERE id = ? AND campaign_id = ?",
        (turn_id, campaign_id),
    ).fetchone()
    if not t_row:
        raise DomainBadRequestError(
            f"Turn '{turn_id}' does not belong to campaign '{campaign_id}'."
        )
    c_row = conn.execute(
        "SELECT id FROM characters WHERE id = ?",
        (clean_viewer,),
    ).fetchone()
    if not c_row:
        raise DomainBadRequestError(f"Viewer character '{clean_viewer}' does not exist.")

    eff_prose = None if witness_mode == "unwitnessed" else pov_prose
    eff_summary = pov_action_summary
    now = utc_now_iso()
    conn.execute(
        """
        INSERT OR REPLACE INTO turn_pov_views (
            turn_id, viewer_actor_id, witness_mode, pov_prose, pov_action_summary,
            source_hash, prompt_version, model_name, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            turn_id,
            clean_viewer,
            witness_mode,
            eff_prose,
            eff_summary,
            str(source_hash),
            int(prompt_version),
            model_name,
            now,
        ),
    )
    return TurnPovViewRecord(
        turn_id=turn_id,
        viewer_actor_id=clean_viewer,
        witness_mode=witness_mode,
        pov_prose=eff_prose,
        pov_action_summary=eff_summary,
        source_hash=str(source_hash),
        prompt_version=int(prompt_version),
        model_name=model_name,
        created_at=now,
    )


def select_uncached_pov_replay_turns(
    branch_turns: Sequence[TurnNodeRecord],
    existing_views: Mapping[str, TurnPovViewRecord],
    viewer_actor_id: str,
    *,
    scope: PovReplayScope = "recent_window",
    recent_limit: int = 20,
    before_turn_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[TurnNodeRecord]:
    """Return chronological un-cached/stale witnessed turns on the active branch for `scope`."""
    if scope not in ("recent_window", "earlier_backfill", "all_from_cut"):
        raise DomainBadRequestError(
            "scope must be 'recent_window', 'earlier_backfill', or 'all_from_cut'."
        )
    clean_viewer = (viewer_actor_id or "").strip()
    if not clean_viewer or not branch_turns:
        return []

    witnessed_indices = [
        idx
        for idx, t in enumerate(branch_turns)
        if classify_turn_witness_mode(
            t, clean_viewer, persona_character_id=persona_character_id
        )
        == "witnessed"
    ]
    if not witnessed_indices:
        return []

    eff_limit = max(1, int(recent_limit))
    if scope == "recent_window":
        target_indices = witnessed_indices[-eff_limit:]
    elif scope == "earlier_backfill":
        if before_turn_id is not None:
            branch_idx_by_id = {t.id: i for i, t in enumerate(branch_turns)}
            if before_turn_id not in branch_idx_by_id:
                raise KeyError(
                    f"Turn '{before_turn_id}' not found on active campaign branch"
                )
            cutoff_idx = branch_idx_by_id[before_turn_id]
            target_indices = [i for i in witnessed_indices if i < cutoff_idx]
        else:
            target_indices = (
                witnessed_indices[:-eff_limit]
                if len(witnessed_indices) > eff_limit
                else witnessed_indices
            )
    else:
        target_indices = witnessed_indices

    uncached: list[TurnNodeRecord] = []
    for idx in target_indices:
        turn = branch_turns[idx]
        existing = existing_views.get(turn.id)
        expected_hash = compute_pov_view_source_hash(
            turn,
            clean_viewer,
            witness_mode="witnessed",
            ancestor_turns=branch_turns[:idx],
            persona_character_id=persona_character_id,
        )
        is_fresh = (
            existing is not None
            and existing.witness_mode == "witnessed"
            and existing.source_hash == expected_hash
            and bool(existing.pov_prose and existing.pov_prose.strip())
        )
        if not is_fresh:
            uncached.append(turn)
    return uncached
