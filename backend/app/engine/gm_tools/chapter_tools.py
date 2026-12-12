"""Chapter reading and proposal-only editing tool handlers for Campaign Neuromancer."""

from __future__ import annotations

from typing import Any

from app.engine.gm_tools.chapter_proposals import (
    resolve_active_chapter,
    validate_and_stage_chapter_proposal,
)
from app.engine.gm_tools.definitions import MAX_GM_PROPOSALS_PER_TURN
from app.schemas.gm import (
    GmChapterProposal,
    GmCodexProposal,
    GmMovementProposal,
    GmSourceRef,
)
from app.schemas.turn import CampaignStateBundle

ToolProposal = GmCodexProposal | GmMovementProposal | GmChapterProposal
ToolResult = tuple[dict[str, Any], list[GmSourceRef], ToolProposal | None]

DEFAULT_CHAPTER_READ_CHARS = 6000
MIN_CHAPTER_READ_CHARS = 500
MAX_CHAPTER_READ_CHARS = 12000


def _slice_chapter_prose_cleanly(
    prose: str, offset_chars: int, limit_chars: int
) -> tuple[str, int, bool, int | None]:
    """Slice `prose` starting at `offset_chars`, snapping end to a newline boundary when helpful."""
    total = len(prose)
    if total == 0 or offset_chars >= total:
        return "", total, False, None

    raw_end = min(total, offset_chars + limit_chars)
    if raw_end < total:
        min_snap = offset_chars + max(200, limit_chars // 2)
        para_break = prose.rfind("\n\n", min_snap, raw_end + 1)
        if para_break != -1:
            raw_end = para_break + 2
        else:
            line_break = prose.rfind("\n", min_snap, raw_end + 1)
            if line_break != -1:
                raw_end = line_break + 1

    chunk = prose[offset_chars:raw_end]
    has_more = raw_end < total
    return chunk, raw_end, has_more, (raw_end if has_more else None)


def _tool_get_campaign_chapter(
    *,
    bundle: CampaignStateBundle,
    args: dict[str, Any],
) -> ToolResult:
    """Read full chapter metadata and paginated `novel_prose` (excluding `steering_note`)."""
    sources: list[GmSourceRef] = []
    raw_cid = str(args.get("chapter_id") or "").strip() or None
    raw_num_val = args.get("chapter_number")
    raw_num: int | None = None
    if raw_num_val is not None:
        try:
            raw_num = int(raw_num_val)
        except (TypeError, ValueError):
            return {"error": "Invalid chapter_number."}, sources, None

    chapter = resolve_active_chapter(bundle, chapter_id=raw_cid, chapter_number=raw_num)
    if chapter is None:
        return {"error": "Chapter not found on the active branch."}, sources, None

    try:
        offset_chars = max(0, int(args.get("offset_chars") or 0))
    except (TypeError, ValueError):
        offset_chars = 0
    try:
        limit_chars = int(args.get("limit_chars") or DEFAULT_CHAPTER_READ_CHARS)
    except (TypeError, ValueError):
        limit_chars = DEFAULT_CHAPTER_READ_CHARS
    limit_chars = max(MIN_CHAPTER_READ_CHARS, min(MAX_CHAPTER_READ_CHARS, limit_chars))

    prose = (chapter.novel_prose or "").replace("\r\n", "\n")
    chunk, _end_idx, has_more, next_offset = _slice_chapter_prose_cleanly(
        prose, offset_chars, limit_chars
    )
    title_lbl = (chapter.title or "").strip() or f"Chapter {chapter.chapter_number}"
    sources.append(
        GmSourceRef(
            kind="chapter",
            id=chapter.id,
            label=f"Chapter {chapter.chapter_number}: {title_lbl}",
        )
    )
    return (
        {
            "id": chapter.id,
            "chapter_number": chapter.chapter_number,
            "title": chapter.title,
            "summary": chapter.summary,
            "status": chapter.status,
            "user_edited": bool(chapter.user_edited),
            "pov_mode": chapter.pov_mode,
            "length_preset": chapter.length_preset,
            "start_turn_depth": chapter.start_turn_depth,
            "end_turn_depth": chapter.end_turn_depth,
            "turn_count": chapter.turn_count,
            "total_prose_chars": len(prose),
            "offset_chars": offset_chars,
            "returned_chars": len(chunk),
            "has_more": has_more,
            "next_offset_chars": next_offset,
            "chapter_prose": f"<chapter_prose>\n{chunk}\n</chapter_prose>" if chunk else "",
        },
        sources,
        None,
    )


def _tool_propose_chapter_update(
    *,
    bundle: CampaignStateBundle,
    args: dict[str, Any],
    emitted_proposals: list[ToolProposal],
) -> ToolResult:
    """Validate and stage a non-mutating chapter update proposal card."""
    sources: list[GmSourceRef] = []
    if len(emitted_proposals) >= MAX_GM_PROPOSALS_PER_TURN:
        return (
            {
                "error": (
                    f"Maximum proposal limit ({MAX_GM_PROPOSALS_PER_TURN}) reached for this turn. "
                    "Summarize what is staged so far."
                )
            },
            sources,
            None,
        )

    existing_chapter_ids = {
        p.chapter_id for p in emitted_proposals if isinstance(p, GmChapterProposal)
    }
    proposal, err = validate_and_stage_chapter_proposal(
        bundle,
        args=args,
        existing_chapter_ids=existing_chapter_ids,
    )
    if err is not None or proposal is None:
        return {"error": err or "Invalid chapter update proposal."}, sources, None

    sources.append(
        GmSourceRef(
            kind="chapter",
            id=proposal.chapter_id,
            label=f"Chapter {proposal.chapter_number}: {proposal.chapter_title}",
        )
    )
    return (
        {
            "staged": True,
            "proposal_id": proposal.id,
            "chapter_id": proposal.chapter_id,
            "chapter_number": proposal.chapter_number,
            "change_count": len(proposal.changes),
            "changes": [
                {"change_id": c.change_id, "field": c.field, "label": c.label}
                for c in proposal.changes
            ],
            "note": "Staged as an interactive diff card. Do NOT claim the chapter is already saved.",
        },
        sources,
        proposal,
    )
