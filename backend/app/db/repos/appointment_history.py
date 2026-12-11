"""Branch-safe archived appointment history repository mixin."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import sqlite3
from typing import Any, Literal

from app.db.repos.base import utc_now_iso


@dataclass(frozen=True)
class AppointmentHistoryRow:
    """Persistable row payload for a completed or missed appointment."""

    unit_kind: Literal["solo", "party"]
    unit_id: str
    appointment_id: str
    group_id: str | None
    outcome: Literal["completed", "missed"]
    outcome_subtype: str
    location_id: str
    scheduled_arrival_at: str
    terminal_at: str
    started_at: str | None
    appointment_json: str
    attended_keys_json: str
    no_show_keys_json: str


def _make_history_id(
    campaign_id: str,
    turn_id: str,
    unit_kind: str,
    unit_id: str,
    appointment_id: str,
) -> str:
    raw = f"{campaign_id}:{turn_id}:{unit_kind}:{unit_id}:{appointment_id}".encode()
    return f"apphist_{hashlib.sha256(raw).hexdigest()[:12]}"


class AppointmentHistoryMixin:
    """CRUD helpers for branch-scoped archived campaign appointments."""

    @staticmethod
    def upsert_appointment_history_rows_conn(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        turn_id: str,
        rows: Sequence[AppointmentHistoryRow | Mapping[str, Any]],
    ) -> None:
        if not rows:
            return
        now = utc_now_iso()
        for item in rows:
            if isinstance(item, AppointmentHistoryRow):
                u_kind = item.unit_kind
                u_id = item.unit_id
                appt_id = item.appointment_id
                grp_id = item.group_id
                outcome = item.outcome
                subtype = item.outcome_subtype
                loc_id = item.location_id
                sched = item.scheduled_arrival_at
                term = item.terminal_at
                started = item.started_at
                appt_json = item.appointment_json
                att_json = item.attended_keys_json
                ns_json = item.no_show_keys_json
            else:
                u_kind = str(item["unit_kind"])
                u_id = str(item["unit_id"])
                appt_id = str(item["appointment_id"])
                grp_id = item.get("group_id")
                outcome = str(item["outcome"])
                subtype = str(item["outcome_subtype"])
                loc_id = str(item["location_id"])
                sched = str(item["scheduled_arrival_at"])
                term = str(item["terminal_at"])
                started = item.get("started_at")
                raw_aj = item.get("appointment_json")
                appt_json = raw_aj if isinstance(raw_aj, str) else json.dumps(raw_aj or {})
                raw_ak = item.get("attended_keys_json")
                att_json = raw_ak if isinstance(raw_ak, str) else json.dumps(list(raw_ak or []))
                raw_nk = item.get("no_show_keys_json")
                ns_json = raw_nk if isinstance(raw_nk, str) else json.dumps(list(raw_nk or []))
            row_id = _make_history_id(campaign_id, turn_id, u_kind, u_id, appt_id)
            conn.execute(
                """
                INSERT INTO campaign_appointment_history (
                    id, campaign_id, created_at_turn_id, unit_kind, unit_id,
                    appointment_id, group_id, outcome, outcome_subtype, location_id,
                    scheduled_arrival_at, terminal_at, started_at, appointment_json,
                    attended_keys_json, no_show_keys_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    group_id = excluded.group_id,
                    outcome = excluded.outcome,
                    outcome_subtype = excluded.outcome_subtype,
                    location_id = excluded.location_id,
                    scheduled_arrival_at = excluded.scheduled_arrival_at,
                    terminal_at = excluded.terminal_at,
                    started_at = excluded.started_at,
                    appointment_json = excluded.appointment_json,
                    attended_keys_json = excluded.attended_keys_json,
                    no_show_keys_json = excluded.no_show_keys_json
                """,
                (
                    row_id,
                    campaign_id,
                    turn_id,
                    u_kind,
                    u_id,
                    appt_id,
                    grp_id,
                    outcome,
                    subtype,
                    loc_id,
                    sched,
                    term,
                    started,
                    appt_json,
                    att_json,
                    ns_json,
                    now,
                ),
            )

    def list_campaign_appointment_history(
        self,
        campaign_id: str,
        *,
        branch_turn_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            rows = conn.execute(
                """
                SELECT id, campaign_id, created_at_turn_id, unit_kind, unit_id,
                       appointment_id, group_id, outcome, outcome_subtype, location_id,
                       scheduled_arrival_at, terminal_at, started_at, appointment_json,
                       attended_keys_json, no_show_keys_json, created_at
                FROM campaign_appointment_history
                WHERE campaign_id = ?
                ORDER BY terminal_at ASC, scheduled_arrival_at ASC, id ASC
                """,
                (campaign_id,),
            ).fetchall()
        finally:
            conn.close()
        out: list[dict[str, Any]] = []
        for r in rows:
            if branch_turn_ids is not None and str(r["created_at_turn_id"]) not in branch_turn_ids:
                continue
            out.append(dict(r))
        return out
