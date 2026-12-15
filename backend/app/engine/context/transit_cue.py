"""Compact Zone 4 / Phase 3 <recent_transit> cue builder for trailing fast-travel runs."""

from __future__ import annotations

from collections.abc import Sequence

from app.schemas.turn import TurnNodeRecord


def format_recent_fast_travel_cue(branch_turns: Sequence[TurnNodeRecord]) -> str:
    """Format a compact one-line <recent_transit> summary for trailing `__fast_travel__` hops."""
    if not branch_turns:
        return ""
    trailing: list[TurnNodeRecord] = []
    for turn in reversed(branch_turns):
        if turn.actor_id != "__fast_travel__":
            break
        trailing.append(turn)
    if not trailing:
        return ""
    trailing.reverse()

    hops = [
        t.post_turn.fast_travel
        for t in trailing
        if t.post_turn is not None and t.post_turn.fast_travel is not None
    ]
    if not hops:
        return ""

    route_names: list[str] = [hops[0].from_location_name]
    for hop in hops:
        if hop.to_location_name:
            route_names.append(hop.to_location_name)
    total_minutes = sum(max(1, int(hop.elapsed_minutes)) for hop in hops)

    details: list[str] = [f"{total_minutes} min elapsed"]
    last_companions = hops[-1].companion_names
    if last_companions:
        details.append(f"accompanied by {', '.join(last_companions)}")
    notable_access = [
        (
            f"used {hop.via_item_name}"
            if hop.via_item_name
            else (
                "via standing clearance"
                if hop.access_status == "accessible_clearance"
                else (
                    "via unlocked passage"
                    if hop.access_status == "branch_unlocked"
                    else ""
                )
            )
        )
        for hop in hops
    ]
    unique_access = list(dict.fromkeys(a for a in notable_access if a))
    if unique_access:
        details.append("; ".join(unique_access))

    route_str = " -> ".join(route_names)
    return f"<recent_transit>Player recently fast-traveled: {route_str} ({'; '.join(details)}).</recent_transit>"


def append_recent_fast_travel_cue(
    base_cue: str | None,
    *,
    branch_turns: Sequence[TurnNodeRecord],
) -> str:
    """Append trailing `<recent_transit>` line onto an existing arrival cue string."""
    lines: list[str] = [base_cue.strip()] if base_cue and base_cue.strip() else []
    transit = format_recent_fast_travel_cue(branch_turns)
    if transit:
        lines.append(transit)
    return "\n".join(lines)
