"""Pure temporal causality filter for Save World from Campaign history lore."""

from __future__ import annotations

from collections.abc import Sequence

from app.schemas.world import (
    CampaignSaveWorldFutureHistoryCounts,
    LoreNode,
    normalize_lore_event_timestamp,
    parse_lore_canonical_timestamp,
    parse_lore_date_only,
)


def is_campaign_created_lore(lore: LoreNode) -> bool:
    """Return True if a LoreNode was authored or forked during a campaign rather than the base world."""
    return lore.campaign_id is not None or lore.created_at_turn_id is not None


def is_history_lore_within_starting_clock(
    lore: LoreNode,
    target_starting_timestamp: str,
    *,
    use_current_clock: bool,
) -> bool:
    """Return True when a lore entry is at or before `target_starting_timestamp` (or undated)."""
    if lore.category != "history":
        return True
    clean_event_ts = normalize_lore_event_timestamp(lore.event_timestamp, strict=False)
    if not clean_event_ts:
        return True
    clean_target = (target_starting_timestamp or "").strip()
    if not clean_target:
        return True
    if clean_event_ts.lower() == clean_target.lower():
        return True

    target_dt = parse_lore_canonical_timestamp(clean_target)
    target_date = target_dt.date() if target_dt is not None else parse_lore_date_only(clean_target)
    ev_dt = parse_lore_canonical_timestamp(clean_event_ts)
    ev_date = parse_lore_date_only(clean_event_ts)

    if target_dt is not None and ev_dt is not None:
        return ev_dt <= target_dt
    if target_date is not None and ev_date is not None:
        return ev_date <= target_date
    if target_date is not None and ev_dt is not None:
        return ev_dt.date() <= target_date

    # Unparseable custom/fantasy calendar: fall back to campaign provenance
    if not is_campaign_created_lore(lore):
        return True
    return bool(use_current_clock)


def compute_future_history_excluded_counts(
    visible_lore_items: Sequence[LoreNode],
    *,
    base_starting_timestamp: str,
    current_world_timestamp: str,
) -> CampaignSaveWorldFutureHistoryCounts:
    """Count dated history entries excluded by the clock cutoff across all 4 option combinations."""
    effective_current = (current_world_timestamp or "").strip() or base_starting_timestamp

    def _count_for(*, include_major: bool, use_current: bool) -> int:
        target_ts = effective_current if use_current else base_starting_timestamp
        excluded = 0
        for ln in visible_lore_items:
            if ln.category != "history":
                continue
            if ln.is_major_event and is_campaign_created_lore(ln) and not include_major:
                continue
            if not is_history_lore_within_starting_clock(ln, target_ts, use_current_clock=use_current):
                excluded += 1
        return excluded

    return CampaignSaveWorldFutureHistoryCounts(
        base_clock_without_major=_count_for(include_major=False, use_current=False),
        base_clock_with_major=_count_for(include_major=True, use_current=False),
        current_clock_without_major=_count_for(include_major=False, use_current=True),
        current_clock_with_major=_count_for(include_major=True, use_current=True),
    )


def filter_lore_nodes_for_save(
    nodes: Sequence[LoreNode],
    *,
    include_major_events: bool,
    target_starting_timestamp: str,
    use_current_clock: bool,
    allow_future_history: bool,
) -> tuple[list[LoreNode], int, int]:
    """Filter lore nodes by major-event gating and starting-clock cutoff, returning `(kept, avail, included)`."""
    kept: list[LoreNode] = []
    available = 0
    included = 0
    for ln in nodes:
        is_camp_major = ln.is_major_event and is_campaign_created_lore(ln)
        if is_camp_major:
            available += 1
            if not include_major_events:
                continue
        if not allow_future_history and not is_history_lore_within_starting_clock(
            ln, target_starting_timestamp, use_current_clock=use_current_clock
        ):
            continue
        if is_camp_major:
            included += 1
        kept.append(ln)
    return kept, available, included
