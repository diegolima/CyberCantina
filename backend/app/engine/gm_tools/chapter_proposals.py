"""Validation, snapshot hashing, and hunk application for Campaign Neuromancer chapter proposals."""

from __future__ import annotations

import hashlib
import itertools
import json
from typing import Any
import uuid

from app.db.repos.base import utc_now_iso
from app.schemas.chapter import (
    CampaignChapterRecord,
    ChapterMetadataLLMOutput,
    ChapterTagStreamFilter,
    strip_chapter_reasoning_tags,
)
from app.schemas.gm import (
    GmChapterChangeItem,
    GmChapterProposal,
    GmChapterProseEditInput,
)
from app.schemas.turn import CampaignStateBundle

MAX_FULL_REPLACE_CURRENT_CHARS = 4000
MAX_PROSE_HUNKS_PER_PROPOSAL = 12


class ChapterProposalError(Exception):
    """Curated error raised during chapter proposal confirmation."""

    status_code: int = 400

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class ChapterProposalValidationError(ChapterProposalError):
    """Raised when selected change IDs, inline edits, or hunks are invalid."""

    status_code = 422


class ChapterProposalConflictError(ChapterProposalError):
    """Raised when the chapter changed or started generating since staging."""

    status_code = 409


def _strip_tags_preserve_ws(text: str) -> str:
    flt = ChapterTagStreamFilter()
    return flt.feed(text) + flt.flush()


def compute_chapter_snapshot_hash(chapter: CampaignChapterRecord) -> str:
    """Compute canonical SHA-256 over the chapter content & boundary identity."""
    payload = {
        "id": chapter.id,
        "start_turn_id": chapter.start_turn_id,
        "end_turn_id": chapter.end_turn_id,
        "title": chapter.title or "",
        "summary": chapter.summary or "",
        "novel_prose": chapter.novel_prose or "",
        "status": chapter.status,
        "updated_at": chapter.updated_at,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def resolve_active_chapter(
    bundle: CampaignStateBundle,
    *,
    chapter_id: str | None = None,
    chapter_number: int | None = None,
) -> CampaignChapterRecord | None:
    """Resolve an active-branch chapter by ID or 1-based branch chapter number."""
    chapters = list(bundle.chapters or [])
    cid = (chapter_id or "").strip()
    if cid:
        found = next((c for c in chapters if c.id == cid), None)
        if found is not None:
            return found
    if chapter_number is not None:
        return next((c for c in chapters if c.chapter_number == chapter_number), None)
    return None


def _build_hunk_changes(
    current_prose: str,
    raw_edits: list[Any],
    start_seq: int,
) -> tuple[list[GmChapterChangeItem], str | None]:
    if len(raw_edits) > MAX_PROSE_HUNKS_PER_PROPOSAL:
        return [], f"At most {MAX_PROSE_HUNKS_PER_PROPOSAL} prose_edits hunks are allowed per proposal."

    spans: list[tuple[int, int, GmChapterChangeItem]] = []
    for idx, raw_item in enumerate(raw_edits, start=1):
        try:
            parsed = GmChapterProseEditInput.model_validate(raw_item)
        except Exception:
            return [], f"Invalid prose_edits[{idx - 1}] payload; expected {{old_text, new_text}}."

        old_norm = parsed.old_text.replace("\r\n", "\n")
        new_norm = _strip_tags_preserve_ws(parsed.new_text.replace("\r\n", "\n"))
        if not old_norm:
            return [], f"prose_edits[{idx - 1}].old_text must not be empty."

        matches = current_prose.count(old_norm)
        if matches == 0:
            return (
                [],
                f"No exact match found for prose_edits[{idx - 1}].old_text; call `get_campaign_chapter` to copy exact verbatim text.",
            )
        if matches > 1:
            return (
                [],
                f"Matched {matches} occurrences for prose_edits[{idx - 1}].old_text; include 1–2 surrounding sentences so it matches uniquely.",
            )
        if old_norm == new_norm:
            continue

        start_idx = current_prose.find(old_norm)
        end_idx = start_idx + len(old_norm)
        line_start = current_prose[:start_idx].count("\n") + 1
        line_end = current_prose[:end_idx].count("\n") + 1
        ctx_before = current_prose[max(0, start_idx - 80) : start_idx]
        ctx_after = current_prose[end_idx : min(len(current_prose), end_idx + 80)]
        chg = GmChapterChangeItem(
            change_id=f"chg_{start_seq + len(spans):02d}",
            field="prose_hunk",
            label=(
                f"Prose Edit #{len(spans) + 1} (line {line_start})"
                if line_start == line_end
                else f"Prose Edit #{len(spans) + 1} (lines {line_start}–{line_end})"
            ),
            before_text=old_norm,
            after_text=new_norm,
            context_before=ctx_before,
            context_after=ctx_after,
            rationale=strip_chapter_reasoning_tags(parsed.rationale)[:300],
            applied=False,
        )
        spans.append((start_idx, end_idx, chg))

    sorted_spans = sorted(spans, key=lambda item: (item[0], item[1]))
    for prev, curr in itertools.pairwise(sorted_spans):
        if prev[1] > curr[0]:
            return (
                [],
                "Overlapping prose_edits hunks detected; merge adjacent edits into a single hunk.",
            )
    return [item[2] for item in sorted_spans], None


def validate_and_stage_chapter_proposal(
    bundle: CampaignStateBundle,
    *,
    args: dict[str, Any],
    existing_chapter_ids: set[str],
) -> tuple[GmChapterProposal | None, str | None]:
    """Validate `propose_chapter_update` inputs and return `(proposal, error_msg)`."""
    raw_cid = str(args.get("chapter_id") or "").strip() or None
    raw_num_val = args.get("chapter_number")
    raw_num: int | None = None
    if raw_num_val is not None:
        try:
            raw_num = int(raw_num_val)
        except (TypeError, ValueError):
            return None, "Invalid chapter_number."

    chapter = resolve_active_chapter(bundle, chapter_id=raw_cid, chapter_number=raw_num)
    if chapter is None:
        return None, "Chapter not found on the active branch."
    if chapter.status == "generating":
        return None, "Cannot propose edits while this chapter is currently generating."
    if chapter.id in existing_chapter_ids:
        return None, "A chapter update proposal for this chapter was already staged this turn."

    changes: list[GmChapterChangeItem] = []

    raw_title = args.get("title")
    if raw_title is not None:
        clean_title = ChapterMetadataLLMOutput._clean_single_line(
            strip_chapter_reasoning_tags(str(raw_title))
        )
        if not clean_title:
            return None, "Proposed chapter title must not be empty."
        if len(clean_title) > 120:
            return None, "Proposed chapter title must be <= 120 characters."
        if clean_title != (chapter.title or "").strip():
            changes.append(
                GmChapterChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field="title",
                    label="Chapter Title",
                    before_text=chapter.title or "",
                    after_text=clean_title,
                    rationale="Updated chapter title.",
                )
            )

    raw_summary = args.get("summary")
    if raw_summary is not None:
        clean_summary = ChapterMetadataLLMOutput._clean_single_line(
            strip_chapter_reasoning_tags(str(raw_summary))
        )
        if not clean_summary:
            return None, "Proposed chapter summary must not be empty."
        if len(clean_summary) > 280:
            return None, "Proposed chapter summary must be <= 280 characters."
        if clean_summary != (chapter.summary or "").strip():
            changes.append(
                GmChapterChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field="summary",
                    label="Chapter Summary",
                    before_text=chapter.summary or "",
                    after_text=clean_summary,
                    rationale="Updated collapsed card summary.",
                )
            )

    raw_edits = args.get("prose_edits")
    raw_full = args.get("replace_full_prose")
    if raw_edits is not None and raw_full is not None:
        return None, "Provide either `prose_edits` OR `replace_full_prose`, not both."

    current_prose = (chapter.novel_prose or "").replace("\r\n", "\n")
    if raw_full is not None:
        if current_prose.strip() and len(current_prose) > MAX_FULL_REPLACE_CURRENT_CHARS:
            return (
                None,
                f"Chapter prose exceeds {MAX_FULL_REPLACE_CURRENT_CHARS} characters; use targeted `prose_edits` hunks instead.",
            )
        clean_full = strip_chapter_reasoning_tags(str(raw_full).replace("\r\n", "\n"))
        if not clean_full.strip():
            return None, "replace_full_prose must not be empty."
        if clean_full != current_prose.strip():
            changes.append(
                GmChapterChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field="novel_prose_replace",
                    label="Full Chapter Prose",
                    before_text=current_prose,
                    after_text=clean_full,
                    rationale="Full chapter prose draft/replacement.",
                )
            )
    elif raw_edits is not None:
        if not isinstance(raw_edits, list):
            return None, "prose_edits must be a list of {old_text, new_text} objects."
        hunk_items, hunk_err = _build_hunk_changes(current_prose, raw_edits, len(changes) + 1)
        if hunk_err is not None:
            return None, hunk_err
        changes.extend(hunk_items)

    if not changes:
        return None, "No effective changes proposed (supplied values already match the chapter)."

    rationale = strip_chapter_reasoning_tags(str(args.get("rationale") or ""))[:400]
    display_title = (chapter.title or "").strip() or f"Chapter {chapter.chapter_number}"
    proposal = GmChapterProposal(
        id=f"chprop_{uuid.uuid4().hex[:12]}",
        status="pending",
        chapter_id=chapter.id,
        chapter_number=chapter.chapter_number,
        chapter_title=display_title,
        start_turn_depth=chapter.start_turn_depth,
        end_turn_depth=chapter.end_turn_depth,
        snapshot_hash=compute_chapter_snapshot_hash(chapter),
        rationale=rationale,
        changes=changes,
        created_at=utc_now_iso(),
    )
    return proposal, None


def apply_chapter_proposal_changes(
    chapter: CampaignChapterRecord,
    proposal: GmChapterProposal,
    selected_change_ids: list[str],
    edited_values: dict[str, str],
) -> tuple[str, str, str, list[GmChapterChangeItem]]:
    """Validate snapshot/inline edits and apply selected changes atomically."""
    if chapter.status == "generating":
        raise ChapterProposalConflictError(
            "Cannot apply changes while chapter generation is in progress."
        )
    if compute_chapter_snapshot_hash(chapter) != proposal.snapshot_hash:
        raise ChapterProposalConflictError(
            "Chapter changed since this proposal was staged. Ask Neuromancer to re-read and stage a fresh edit."
        )

    valid_ids = {chg.change_id for chg in proposal.changes}
    selected_set = {cid for cid in selected_change_ids if cid in valid_ids}
    if not selected_set or len(selected_set) != len(set(selected_change_ids)):
        raise ChapterProposalValidationError(
            "Select at least one valid proposed change to apply."
        )

    new_title = chapter.title or ""
    new_summary = chapter.summary or ""
    current_prose = (chapter.novel_prose or "").replace("\r\n", "\n")
    new_prose = current_prose
    hunk_patches: list[tuple[int, int, str]] = []
    updated_items: list[GmChapterChangeItem] = []

    for chg in proposal.changes:
        if chg.change_id not in selected_set:
            updated_items.append(chg.model_copy(update={"applied": False}))
            continue

        raw_val = edited_values.get(chg.change_id, chg.after_text)
        if not isinstance(raw_val, str):
            raise ChapterProposalValidationError("Edited change values must be text.")

        if chg.field == "title":
            eff_val = ChapterMetadataLLMOutput._clean_single_line(
                strip_chapter_reasoning_tags(raw_val)
            )
            if not eff_val or len(eff_val) > 120:
                raise ChapterProposalValidationError(
                    "Chapter title must be 1 to 120 characters."
                )
            new_title = eff_val
        elif chg.field == "summary":
            eff_val = ChapterMetadataLLMOutput._clean_single_line(
                strip_chapter_reasoning_tags(raw_val)
            )
            if not eff_val or len(eff_val) > 280:
                raise ChapterProposalValidationError(
                    "Chapter summary must be 1 to 280 characters."
                )
            new_summary = eff_val
        elif chg.field == "novel_prose_replace":
            eff_val = strip_chapter_reasoning_tags(raw_val.replace("\r\n", "\n"))
            if not eff_val.strip():
                raise ChapterProposalValidationError(
                    "Full chapter prose replacement must not be empty."
                )
            new_prose = eff_val
        else:
            eff_val = _strip_tags_preserve_ws(raw_val.replace("\r\n", "\n"))
            old_norm = chg.before_text.replace("\r\n", "\n")
            if not old_norm or current_prose.count(old_norm) != 1:
                raise ChapterProposalConflictError(
                    "Selected prose hunk no longer matches the chapter uniquely."
                )
            start_idx = current_prose.find(old_norm)
            hunk_patches.append((start_idx, start_idx + len(old_norm), eff_val))

        updated_items.append(chg.model_copy(update={"after_text": eff_val, "applied": True}))

    if hunk_patches:
        ordered = sorted(hunk_patches, key=lambda item: (item[0], item[1]))
        for prev, curr in itertools.pairwise(ordered):
            if prev[1] > curr[0]:
                raise ChapterProposalValidationError(
                    "Selected prose hunks overlap and cannot be applied together."
                )
        patched = current_prose
        for start_idx, end_idx, replacement in reversed(ordered):
            patched = f"{patched[:start_idx]}{replacement}{patched[end_idx:]}"
        new_prose = patched

    return new_title, new_summary, new_prose, updated_items
