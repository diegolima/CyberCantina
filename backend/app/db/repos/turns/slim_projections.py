"""Pure projection helpers for slim campaign bundles, turn-tree summaries, and Markdown export."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.db.repos.base import _parse_join_meta_json, _parse_movement_plan_json
from app.schemas.chapter import CampaignChapterRecord, ChapterMarkdownExportResponse
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import MovementPlan
from app.schemas.telemetry import (
    PhaseTelemetrySummary,
    TelemetryPhaseKey,
    TurnTelemetry,
)
from app.schemas.turn import (
    ActiveBranchMajorEventRecord,
    CampaignStateBundle,
    CampaignTurnWindowMeta,
    NON_CHARACTER_ACTORS,
    TurnNodeRecord,
    TurnSpeakerDisplay,
    TurnTreeNodeSummary,
)

_TELEMETRY_PHASE_ORDER: tuple[TelemetryPhaseKey, ...] = (
    "phase1_pre",
    "phase3_cognition",
    "phase4_prose",
    "phase5_clerk",
)


def _fnv1a_32(text: str) -> int:
    h = 0x811C9DC5
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def compute_swipe_group_key(parent_turn_id: str | None, user_message: str) -> str:
    """Return deterministic sibling-group key from `(parent_turn_id, user_message)`."""
    msg = user_message or ""
    return f"{parent_turn_id or 'ROOT'}::{len(msg)}:{_fnv1a_32(msg):08x}"


def _truncate_preview(text: str, max_len: int) -> str:
    cleaned = " ".join((text or "").split()).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return f"{cleaned[: max(1, max_len - 1)].rstrip()}…"


def build_turn_tree_summary(
    turn: TurnNodeRecord,
    *,
    is_on_active_branch: bool,
) -> TurnTreeNodeSummary:
    """Build lightweight TurnTreeNodeSummary from a TurnNodeRecord."""
    cards = turn.post_turn.first_visit_cards if turn.post_turn else []
    loc_title: str | None = None
    if cards:
        loc_card = next((c for c in cards if c.entity_type == "location"), cards[-1])
        if loc_card.title:
            loc_title = loc_card.title
    major_event = turn.post_turn.major_event if turn.post_turn else None
    has_major = bool(major_event and not major_event.deleted)
    notable = (turn.post_turn.notable_event_summary or "").strip() if turn.post_turn else ""
    return TurnTreeNodeSummary(
        id=turn.id,
        parent_turn_id=turn.parent_turn_id,
        depth_index=turn.depth_index,
        actor_id=turn.actor_id,
        pov_actor_id=turn.pov_actor_id,
        created_at=turn.created_at,
        is_bookmarked=bool(turn.is_bookmarked),
        user_note=turn.user_note,
        user_message_preview=_truncate_preview(turn.user_message, 200),
        raw_prose_preview=_truncate_preview(turn.raw_prose, 220),
        swipe_group_key=compute_swipe_group_key(turn.parent_turn_id, turn.user_message),
        active_location_id=turn.world_snapshot.active_location_id,
        first_visit_location_title=loc_title,
        world_timestamp=turn.world_snapshot.world_timestamp,
        notable_event_summary=notable or None,
        has_major_event=has_major,
        is_on_active_branch=is_on_active_branch,
    )


def _extract_speaker_display(turn: TurnNodeRecord) -> TurnSpeakerDisplay | None:
    if turn.speaker_display is not None:
        return turn.speaker_display
    if turn.actor_id in NON_CHARACTER_ACTORS:
        return None
    dict_snap = turn.character_states.get(turn.actor_id)
    single_snap = (
        turn.character_state
        if turn.character_state and turn.character_state.character_id == turn.actor_id
        else None
    )
    if single_snap is not None and (
        single_snap.care_state is not None
        or dict_snap is None
        or dict_snap.care_state is None
    ):
        snap = single_snap
    else:
        snap = dict_snap
    if snap is None:
        return None
    return TurnSpeakerDisplay(
        active_emotion=(snap.care_state.active_emotion if snap.care_state else None) or "default",
        outward_demeanor=(snap.care_state.outward_demeanor if snap.care_state else "") or "",
        mood_label=snap.mood_label or "",
    )


def slim_telemetry(telemetry: TurnTelemetry | None) -> TurnTelemetry | None:
    """Strip non-prose phase telemetry while preserving prose pill and total turn cost."""
    if telemetry is None:
        return None
    total_usd = telemetry.total_cost_usd
    paid_count = telemetry.paid_call_count
    if paid_count is None:
        calc_usd = 0.0
        calc_count = 0
        for pk in _TELEMETRY_PHASE_ORDER:
            ps = telemetry.phases.get(pk)
            if not ps or not ps.calls:
                continue
            for call in ps.calls:
                if call.cost_usd is not None and call.cost_usd >= 0:
                    calc_usd += call.cost_usd
                    calc_count += 1
        if calc_count > 0:
            total_usd = calc_usd
            paid_count = calc_count

    p4 = telemetry.phases.get("phase4_prose")
    slim_phases: dict[TelemetryPhaseKey, PhaseTelemetrySummary] = {}
    if p4 and p4.calls:
        last_call = p4.calls[-1]
        slim_phases["phase4_prose"] = p4.model_copy(
            update={
                "budget_report": None,
                "calls": [last_call],
            }
        )
    return telemetry.model_copy(
        update={
            "total_cost_usd": total_usd,
            "paid_call_count": paid_count,
            "phases": slim_phases,
        }
    )


def project_pov_world_snapshot(
    leaf_snap: Any,
    pov_active_loc_id: str,
    pov_disc: Any,
) -> Any:
    """Project `leaf_snap` discovery ledgers and active location to the active POV."""
    return leaf_snap.model_copy(
        update={
            "active_location_id": pov_active_loc_id,
            "visited_location_ids": list(pov_disc.visited_location_ids),
            "visited_container_ids": list(pov_disc.visited_container_ids),
            "revealed_lore_ids": list(pov_disc.revealed_lore_ids),
            "revealed_edge_ids": list(pov_disc.revealed_edge_ids),
            "revealed_prop_ids": list(pov_disc.revealed_prop_ids),
            "met_character_ids": list(pov_disc.met_character_ids),
        }
    )


def slim_character_state_stub(st: CharacterStateSnapshot) -> CharacterStateSnapshot:
    """Return a minimal CharacterStateSnapshot stub retaining location, join_meta, and in_transit."""
    slim_plan = (
        MovementPlan(mode=st.movement_plan.mode, in_transit=True)
        if st.movement_plan is not None and st.movement_plan.in_transit
        else None
    )
    return CharacterStateSnapshot(
        turn_id=st.turn_id,
        character_id=st.character_id,
        current_location_id=st.current_location_id,
        mood_label="",
        active_want="",
        active_plan="",
        join_meta=st.join_meta,
        movement_plan=slim_plan,
    )


def hydrate_slim_turn_character_stubs_from_rows(
    turns: Sequence[TurnNodeRecord],
    rows: Sequence[Any],
) -> None:
    """Attach minimal CharacterStateSnapshot stubs onto non-tail turns from light SQL rows."""
    stubs_by_turn: dict[str, dict[str, CharacterStateSnapshot]] = {}
    for r in rows:
        tid = str(r["turn_id"])
        cid = str(r["character_id"])
        join_meta = _parse_join_meta_json(r["join_meta_json"])
        mp = _parse_movement_plan_json(r["movement_plan_json"])
        slim_plan = (
            MovementPlan(mode=mp.mode, in_transit=True)
            if mp is not None and mp.in_transit
            else None
        )
        stubs_by_turn.setdefault(tid, {})[cid] = CharacterStateSnapshot(
            turn_id=tid,
            character_id=cid,
            current_location_id=str(r["current_location_id"] or ""),
            mood_label="",
            active_want="",
            active_plan="",
            join_meta=join_meta,
            movement_plan=slim_plan,
        )
    for t in turns:
        if t.id in stubs_by_turn:
            t.character_states = stubs_by_turn[t.id]


def slim_turn_node(turn: TurnNodeRecord) -> TurnNodeRecord:
    """Return a slim copy of an older turn omitting heavy snapshot/recall/telemetry arrays."""
    if turn.is_slim:
        return turn
    speaker_disp = _extract_speaker_display(turn)
    recalled_count = (
        turn.recalled_items_count
        if turn.recalled_items_count is not None
        else len(turn.recalled_items)
    )
    slim_states = {
        cid: slim_character_state_stub(st)
        for cid, st in (turn.character_states or {}).items()
    }
    return turn.model_copy(
        update={
            "is_slim": True,
            "speaker_display": speaker_disp,
            "recalled_items_count": recalled_count,
            "character_state": None,
            "character_states": slim_states,
            "recalled_items": [],
            "telemetry": slim_telemetry(turn.telemetry),
        }
    )


def slim_chapter_record(chapter: CampaignChapterRecord) -> CampaignChapterRecord:
    """Omit chapter novel_prose for slim bundles while preserving presence flag."""
    has_prose = bool(chapter.has_prose or (chapter.novel_prose or "").strip())
    return chapter.model_copy(
        update={
            "novel_prose": "",
            "prose_loaded": False,
            "has_prose": has_prose,
        }
    )


def compute_unchaptered_slice_start(
    branch_ids: list[str],
    chapters: list[CampaignChapterRecord],
) -> int:
    """Return the index of the first unchaptered turn after all closed branch chapters."""
    if not branch_ids or not chapters:
        return 0
    idx_by_id = {tid: idx for idx, tid in enumerate(branch_ids)}
    last_end = -1
    for ch in chapters:
        s_idx = idx_by_id.get(ch.start_turn_id)
        e_idx = idx_by_id.get(ch.end_turn_id)
        if s_idx is not None and e_idx is not None and s_idx <= e_idx:
            if e_idx > last_end:
                last_end = e_idx
    return last_end + 1 if last_end >= 0 else 0


def project_slim_campaign_state_bundle(
    bundle: CampaignStateBundle,
    *,
    unchaptered_limit: int = 25,
) -> CampaignStateBundle:
    """Project a full CampaignStateBundle into slim mobile-safe form."""
    if bundle.bundle_mode == "slim":
        return bundle

    eff_limit = max(5, min(200, int(unchaptered_limit)))
    branch_turns = list(bundle.active_branch_turns)
    active_ids = {t.id for t in branch_turns}
    all_source = bundle.all_turn_nodes if bundle.all_turn_nodes else branch_turns

    turn_tree = [
        build_turn_tree_summary(t, is_on_active_branch=(t.id in active_ids))
        for t in all_source
    ]

    major_events: list[ActiveBranchMajorEventRecord] = []
    for t in branch_turns:
        me = t.post_turn.major_event if t.post_turn else None
        if me is not None and not me.deleted:
            major_events.append(
                ActiveBranchMajorEventRecord(
                    turn_id=t.id,
                    depth_index=t.depth_index,
                    major_event=me,
                )
            )

    prev_char_states: dict[str, CharacterStateSnapshot] = {}
    if len(branch_turns) >= 2:
        prev_char_states = dict(branch_turns[-2].character_states or {})

    branch_ids = [t.id for t in branch_turns]
    unchaptered_start = compute_unchaptered_slice_start(branch_ids, bundle.chapters)
    unchaptered_turns = branch_turns[unchaptered_start:]
    unchaptered_total = len(unchaptered_turns)
    loaded_unchaptered = unchaptered_turns[-eff_limit:] if unchaptered_total > 0 else []
    full_tail_ids = {t.id for t in branch_turns[-2:]}

    slimmed_loaded = [
        t if t.id in full_tail_ids else slim_turn_node(t)
        for t in loaded_unchaptered
    ]
    hidden_count = max(0, unchaptered_total - len(slimmed_loaded))
    oldest_id = slimmed_loaded[0].id if slimmed_loaded else None
    window_meta = CampaignTurnWindowMeta(
        unchaptered_total_count=unchaptered_total,
        loaded_unchaptered_count=len(slimmed_loaded),
        hidden_unchaptered_count=hidden_count,
        oldest_loaded_turn_id=oldest_id,
        has_more_earlier=hidden_count > 0,
    )

    slim_chapters = [slim_chapter_record(ch) for ch in bundle.chapters]

    return bundle.model_copy(
        update={
            "bundle_mode": "slim",
            "active_branch_turns": slimmed_loaded,
            "all_turn_nodes": [],
            "turn_tree": turn_tree,
            "active_branch_major_events": major_events,
            "turn_window": window_meta,
            "previous_turn_character_states": prev_char_states,
            "chapters": slim_chapters,
        }
    )


def format_chapters_markdown_text(
    campaign_name: str,
    chapters: list[CampaignChapterRecord],
) -> ChapterMarkdownExportResponse:
    """Format active-branch chapters into downloadable Markdown novella text."""
    safe_name = (campaign_name or "Campaign Story").strip()
    lines: list[str] = [f"# {safe_name}", ""]
    for ch in chapters:
        title = ch.title.strip() or f"Chapter {ch.chapter_number}"
        lines.append(f"## Chapter {ch.chapter_number}: {title}")
        lines.append(f"<!-- Turns #{ch.start_turn_depth}–#{ch.end_turn_depth} -->")
        if ch.summary.strip():
            lines.append("")
            lines.append(f"*{ch.summary.strip()}*")
        lines.append("")
        lines.append(
            ch.novel_prose.strip() or "*(No novel prose written for this chapter yet.)*"
        )
        lines.append("")
        lines.append("---")
        lines.append("")
    slug = "".join(c if c.isalnum() else "-" for c in safe_name.lower()).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return ChapterMarkdownExportResponse(
        filename=f"{slug or 'campaign'}-story.md",
        markdown="\n".join(lines).rstrip() + "\n",
    )


def apply_slim_world_prop_visibility(
    world_filtered: Any,
    active_loc: Any,
    neighbors: Sequence[Any],
    leaf_snap: Any,
    *,
    gm_lore_unlocked: bool,
    revealed_prop_ids_override: Sequence[str] | None = None,
) -> tuple[Any, Any]:
    """Project effective hidden/revealed location props on slim bundle locations and neighbors."""
    from app.db.repos.turns.props_and_hydration import resolve_effective_location_props

    world_filtered.locations = [
        loc.model_copy(
            update={
                "props": resolve_effective_location_props(
                    loc,
                    leaf_snap,
                    include_hidden=gm_lore_unlocked,
                    preserve_hidden_flag=True,
                    revealed_prop_ids_override=revealed_prop_ids_override,
                )
            }
        )
        for loc in world_filtered.locations
    ]
    updated_active = active_loc.model_copy(
        update={
            "props": resolve_effective_location_props(
                active_loc,
                leaf_snap,
                include_hidden=gm_lore_unlocked,
                preserve_hidden_flag=True,
                revealed_prop_ids_override=revealed_prop_ids_override,
            )
        }
    )
    for nb in neighbors:
        nb.destination = nb.destination.model_copy(
            update={
                "props": resolve_effective_location_props(
                    nb.destination,
                    leaf_snap,
                    include_hidden=gm_lore_unlocked,
                    preserve_hidden_flag=True,
                    revealed_prop_ids_override=revealed_prop_ids_override,
                )
            }
        )
    return world_filtered, updated_active
