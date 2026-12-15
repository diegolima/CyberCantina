"""Player-mode spoiler masking for movement plans, events, and recent arrivals."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    SECRET_ROUTINE_LOCATION_SENTINEL,
)
from app.schemas.world import LocationEdge, is_edge_revealed


def _is_leg_undiscovered_secret(
    from_location_id: str,
    to_location_id: str,
    edges: Sequence[LocationEdge],
    revealed_ids: set[str],
    revealed_pairs: set[tuple[str, str]],
) -> bool:
    matching = [
        e for e in edges if e.from_location_id == from_location_id and e.to_location_id == to_location_id
    ]
    if not matching:
        return False
    for e in matching:
        if (not e.is_secret) or is_edge_revealed(
            e.id, from_location_id, to_location_id, revealed_ids, revealed_pairs
        ):
            return False
    return True


def mask_movement_plan_for_player(
    plan: MovementPlan | None,
    *,
    edges: Sequence[LocationEdge],
    revealed_edge_ids: Sequence[str] | set[str],
    revealed_edge_pairs: Sequence[tuple[str, str]] | set[tuple[str, str]] = (),
    non_secret_reachable_ids: set[str] | None = None,
) -> MovementPlan | None:
    """Strip GM-only secret link hints, targets, and unreachable secret waypoints for Player Mode."""
    if plan is None:
        return None
    r_ids = set(revealed_edge_ids)
    r_pairs = set(revealed_edge_pairs)
    truncated: list[str] = []
    if plan.waypoints and (
        non_secret_reachable_ids is None or plan.waypoints[0] in non_secret_reachable_ids
    ):
        truncated.append(plan.waypoints[0])
        for i in range(len(plan.waypoints) - 1):
            u = plan.waypoints[i]
            v = plan.waypoints[i + 1]
            if _is_leg_undiscovered_secret(u, v, edges, r_ids, r_pairs):
                break
            if non_secret_reachable_ids is not None and v not in non_secret_reachable_ids:
                break
            truncated.append(v)

    update_fields: dict[str, object] = {
        "known_secret_links": [],
        "waypoints": truncated,
    }
    staging_loc = plan.waypoints[0] if plan.waypoints else None
    if (
        non_secret_reachable_ids is None
        and plan.blocked_target_location_id
        and staging_loc is not None
        and _is_leg_undiscovered_secret(staging_loc, plan.blocked_target_location_id, edges, r_ids, r_pairs)
    ):
        update_fields["blocked_target_location_id"] = None
        if plan.status_reason:
            update_fields["status_reason"] = "Route currently blocked."
        if plan.status == "waiting_at_threshold":
            update_fields["status"] = "blocked"
    if non_secret_reachable_ids is not None:
        filtered_bypass = [
            ov
            for ov in plan.bypass_blocked_links
            if ov.from_location_id in non_secret_reachable_ids
            and ov.to_location_id in non_secret_reachable_ids
        ]
        has_secret_routine = any(
            entry.location_id not in non_secret_reachable_ids for entry in plan.routine_entries
        )
        masked_entries = [
            entry.model_copy(
                update={
                    "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                    "label": None,
                }
            )
            if entry.location_id not in non_secret_reachable_ids
            else entry
            for entry in plan.routine_entries
        ]
        has_secret_route = any(
            stop.location_id not in non_secret_reachable_ids for stop in plan.route_stops
        ) or any(tid not in non_secret_reachable_ids for tid in plan.target_location_ids)
        masked_stops = [
            stop.model_copy(
                update={
                    "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                    "label": None,
                }
            )
            if stop.location_id not in non_secret_reachable_ids
            else stop
            for stop in plan.route_stops
        ]
        filtered_targets = [
            tid for tid in plan.target_location_ids if tid in non_secret_reachable_ids
        ]
        has_secret_appts = any(
            appt.location_id not in non_secret_reachable_ids for appt in plan.appointments
        )
        secret_appt_ids = {
            appt.id for appt in plan.appointments if appt.location_id not in non_secret_reachable_ids
        }
        masked_appts = [
            appt.model_copy(
                update={
                    "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                    "label": None,
                    "meeting_with": [],
                    "attended_ids": [],
                    "meeting_with_hidden": bool(appt.meeting_with or appt.meeting_with_hidden),
                }
            )
            if appt.location_id not in non_secret_reachable_ids
            else appt
            for appt in plan.appointments
        ]
        delayed_is_secret = bool(
            plan.delayed_target_location_id
            and plan.delayed_target_location_id not in non_secret_reachable_ids
        )
        staging_loc = plan.waypoints[0] if plan.waypoints else None
        blocked_target_is_secret = bool(
            plan.blocked_target_location_id
            and (
                plan.blocked_target_location_id not in non_secret_reachable_ids
                or (staging_loc is not None and staging_loc not in non_secret_reachable_ids)
                or (
                    staging_loc is not None
                    and _is_leg_undiscovered_secret(
                        staging_loc, plan.blocked_target_location_id, edges, r_ids, r_pairs
                    )
                )
            )
        )
        masked_reason = plan.status_reason
        if masked_reason and (
            has_secret_routine
            or has_secret_route
            or has_secret_appts
            or blocked_target_is_secret
            or "Target location '" in masked_reason
        ):
            masked_reason = "Route currently blocked."

        active_len = len(masked_stops) if masked_stops else len(masked_entries)
        update_fields["routine_entries"] = masked_entries
        update_fields["route_stops"] = masked_stops
        update_fields["appointments"] = masked_appts
        if plan.active_appointment_id and plan.active_appointment_id in secret_appt_ids:
            update_fields["active_appointment_id"] = None
        if plan.route_suspended_by_appointment_id and plan.route_suspended_by_appointment_id in secret_appt_ids:
            update_fields["route_suspended_by_appointment_id"] = None
        update_fields["target_location_ids"] = filtered_targets
        update_fields["target_index"] = min(plan.target_index, active_len - 1) if active_len else 0
        update_fields["bypass_blocked_links"] = filtered_bypass
        update_fields["status_reason"] = masked_reason
        if blocked_target_is_secret:
            update_fields["blocked_target_location_id"] = None
            if plan.status == "waiting_at_threshold":
                update_fields["status"] = "blocked"
        if delayed_is_secret:
            update_fields["delayed_target_location_id"] = None
            update_fields["delayed_label"] = None

    return plan.model_copy(update=update_fields)


def mask_movement_events_for_player(
    events: Sequence[MovementEvent],
    *,
    edges: Sequence[LocationEdge],
    revealed_edge_ids: Sequence[str] | set[str],
    revealed_edge_pairs: Sequence[tuple[str, str]] | set[tuple[str, str]] = (),
    non_secret_reachable_ids: set[str] | None = None,
) -> list[MovementEvent]:
    """Mask undiscovered secret destination/origin details in movement telemetry for Player Mode."""
    r_ids = set(revealed_edge_ids)
    r_pairs = set(revealed_edge_pairs)
    masked: list[MovementEvent] = []
    for ev in events:
        secret_leg = _is_leg_undiscovered_secret(
            ev.from_location_id,
            ev.to_location_id,
            edges,
            r_ids,
            r_pairs,
        )
        secret_next = bool(
            ev.next_waypoint_id
            and _is_leg_undiscovered_secret(
                ev.from_location_id,
                ev.next_waypoint_id,
                edges,
                r_ids,
                r_pairs,
            )
        )
        from_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.from_location_id
            and ev.from_location_id not in non_secret_reachable_ids
        )
        to_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.to_location_id
            and ev.to_location_id not in non_secret_reachable_ids
        )
        next_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.next_waypoint_id
            and ev.next_waypoint_id not in non_secret_reachable_ids
        )
        if not (secret_leg or secret_next or from_hidden or to_hidden or next_hidden):
            masked.append(ev)
            continue
        if ev.kind == "arrived_at_player_location":
            masked.append(
                ev.model_copy(
                    update={
                        "from_location_id": ev.to_location_id,
                        "next_waypoint_id": None,
                    }
                )
            )
        else:
            safe_anchor = "" if from_hidden else ev.from_location_id
            if ev.kind == "in_transit":
                masked_note = f"{ev.unit_name} is in transit."
            elif ev.kind == "excused_departure":
                masked_note = f"{ev.unit_name} excused themselves and left."
            elif ev.kind == "route_departure":
                masked_note = f"{ev.unit_name} departed."
            elif ev.kind == "auto_extracted_routine":
                masked_note = f"{ev.unit_name} adopted a scheduled routine."
            elif ev.kind == "auto_extracted_appointment":
                masked_note = f"{ev.unit_name} updated a scheduled appointment."
            elif ev.kind in ("appointment_started", "appointment_partial_started"):
                masked_note = f"{ev.unit_name} started a scheduled appointment."
            elif ev.kind == "appointment_promoted":
                masked_note = f"{ev.unit_name}'s scheduled appointment attendees arrived."
            elif ev.kind == "appointment_ended_early":
                masked_note = f"{ev.unit_name} ended a scheduled appointment early."
            elif ev.kind == "appointment_completed":
                masked_note = f"{ev.unit_name} completed a scheduled appointment."
            elif ev.kind == "knocked_at_threshold":
                masked_note = f"{ev.unit_name} is waiting off-screen."
            elif ev.kind == "appointment_missed":
                masked_note = f"{ev.unit_name} missed a scheduled appointment."
            else:
                masked_note = f"{ev.unit_name} is moving off-screen."
            masked.append(
                ev.model_copy(
                    update={
                        "from_location_id": safe_anchor,
                        "to_location_id": safe_anchor,
                        "next_waypoint_id": None,
                        "note": masked_note,
                    }
                )
            )
    return masked


def format_recent_arrivals_cue(
    events: Sequence[MovementEvent],
    *,
    location_names: Mapping[str, str],
    active_location_id: str,
) -> str:
    """Format a concise 1-turn arrival cue block for Phase 3 Cognition and Zone 4."""
    arrivals = [
        ev
        for ev in events
        if ev.kind == "arrived_at_player_location" and ev.to_location_id == active_location_id
    ]
    if not arrivals:
        return ""
    lines: list[str] = ["<recent_arrivals>"]
    room_name = location_names.get(active_location_id, active_location_id)
    for ev in arrivals:
        origin_name = (
            location_names.get(ev.from_location_id, ev.from_location_id)
            if ev.from_location_id and ev.from_location_id != active_location_id
            else "nearby"
        )
        if ev.unit_kind == "party":
            lines.append(
                f"- Group '{ev.unit_name}' just arrived at {room_name} (from {origin_name})."
            )
        else:
            lines.append(
                f"- {ev.unit_name} just arrived at {room_name} (from {origin_name})."
            )
    lines.append("</recent_arrivals>")
    return "\n".join(lines)
