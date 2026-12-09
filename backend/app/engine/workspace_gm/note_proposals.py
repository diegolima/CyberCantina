"""User Note sparse-patch proposal builder and atomic applier for Workspace Neuromancer."""

from __future__ import annotations

import uuid
from typing import Any

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
    compute_note_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.auth import UserProfile
from app.schemas.character import sanitize_character_markup
from app.schemas.note import UserNoteRecord
from app.schemas.workspace_gm import (
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

_CHAR_NOTE_REJECT_MSG = (
    "Character creator notes ('char_note_*') are read-only in Notes so Character "
    "Copy-on-Write and versioning remain intact. Use propose_asset_changes with "
    "kind='character' and field='creator_notes' instead."
)


def _find_editable_note(
    repo: CantinaRepository, user: UserProfile, note_id_or_title: str
) -> UserNoteRecord:
    q = note_id_or_title.strip()
    if q.startswith("char_note_"):
        raise ProposalValidationError(_CHAR_NOTE_REJECT_MSG)

    notes = repo.list_user_notes(user.id)
    match = next((n for n in notes if n.id == q), None)
    if match is None:
        q_cf = q.casefold()
        match = next((n for n in notes if (n.title or "").strip().casefold() == q_cf), None)
    if match is None:
        raise ProposalNotFoundError("Note not found or not accessible.")
    if match.is_character_note or match.id.startswith("char_note_"):
        raise ProposalValidationError(_CHAR_NOTE_REJECT_MSG)
    return match


def _clean_tags(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        raise ProposalValidationError("Note tags must be a list of strings.")
    return [
        t
        for t in (sanitize_character_markup(str(x), single_line=True).strip().lstrip("#") for x in raw)
        if t
    ]


def _build_note_create_proposal(
    *,
    summary: str,
    title: str | None,
    content: str | None,
    tags: list[str] | None,
    is_starred: bool | None,
) -> tuple[WorkspaceGmProposal, list[WorkspaceGmSourceRef]]:
    clean_title = sanitize_character_markup(str(title or ""), single_line=True).strip()[:200]
    clean_content = sanitize_character_markup(str(content or ""))
    clean_tags = _clean_tags(tags) if tags is not None else []
    starred = bool(is_starred) if is_starred is not None else False
    if not clean_title and not clean_content.strip():
        raise ProposalValidationError("New note proposal requires a title or content.")

    changes: list[WorkspaceGmChangeItem] = [
        WorkspaceGmChangeItem(
            change_id="chg_01",
            field_path="title",
            op="set",
            label="Note Title",
            value_kind="string",
            before="",
            after=clean_title,
            editable_inline=True,
            rationale="Title for new scratchpad note.",
        ),
        WorkspaceGmChangeItem(
            change_id="chg_02",
            field_path="content",
            op="set",
            label="Note Content",
            value_kind="multiline",
            before="",
            after=clean_content,
            editable_inline=True,
            rationale="Draft note body.",
        ),
    ]
    if clean_tags:
        changes.append(
            WorkspaceGmChangeItem(
                change_id="chg_03",
                field_path="tags",
                op="set",
                label="Note Tags",
                value_kind="string_list",
                before=[],
                after=clean_tags,
                editable_inline=True,
                rationale="Categorization tags.",
            )
        )
    if is_starred is not None:
        changes.append(
            WorkspaceGmChangeItem(
                change_id=f"chg_{len(changes) + 1:02d}",
                field_path="is_starred",
                op="set",
                label="Pin / Star Note",
                value_kind="boolean",
                before=False,
                after=starred,
                editable_inline=False,
                rationale="Pin note visibility.",
            )
        )

    target_label = clean_title or "New Note"
    proposal = WorkspaceGmProposal(
        proposal_id=f"nprop_{uuid.uuid4().hex[:12]}",
        domain="note",
        target_kind="note",
        operation="create",
        target_id=None,
        target_label=target_label,
        summary=(summary or f"Create note '{target_label}'").strip()[:500],
        status="pending",
        changes=changes,
    )
    return proposal, []


def _build_note_update_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    note_id_or_title: str | None,
    summary: str,
    title: str | None,
    content: str | None,
    tags: list[str] | None,
    is_starred: bool | None,
) -> tuple[WorkspaceGmProposal, list[WorkspaceGmSourceRef]]:
    if not note_id_or_title or not note_id_or_title.strip():
        raise ProposalValidationError("Updating a note requires note_id_or_title.")
    note = _find_editable_note(repo, user, note_id_or_title)
    changes: list[WorkspaceGmChangeItem] = []
    if title is not None:
        clean_title = sanitize_character_markup(title, single_line=True).strip()[:200]
        if clean_title != note.title:
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field_path="title",
                    op="set",
                    label="Note Title",
                    value_kind="string",
                    before=note.title,
                    after=clean_title,
                    editable_inline=True,
                    rationale="Update note title.",
                )
            )
    if content is not None:
        clean_content = sanitize_character_markup(content)
        if clean_content != note.content:
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field_path="content",
                    op="set",
                    label="Note Content",
                    value_kind="multiline",
                    before=note.content,
                    after=clean_content,
                    editable_inline=True,
                    rationale="Update note content.",
                )
            )
    if tags is not None:
        clean_tags = _clean_tags(tags)
        if clean_tags != list(note.tags):
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{len(changes) + 1:02d}",
                    field_path="tags",
                    op="set",
                    label="Note Tags",
                    value_kind="string_list",
                    before=list(note.tags),
                    after=clean_tags,
                    editable_inline=True,
                    rationale="Update note tags.",
                )
            )
    if is_starred is not None and bool(is_starred) != bool(note.is_starred):
        changes.append(
            WorkspaceGmChangeItem(
                change_id=f"chg_{len(changes) + 1:02d}",
                field_path="is_starred",
                op="set",
                label="Pin / Star Note",
                value_kind="boolean",
                before=bool(note.is_starred),
                after=bool(is_starred),
                editable_inline=False,
                rationale="Update starred status.",
            )
        )
    if not changes:
        raise ProposalValidationError("Proposed note edits matched existing values (no changes needed).")

    label = note.title or "(Untitled Note)"
    proposal = WorkspaceGmProposal(
        proposal_id=f"nprop_{uuid.uuid4().hex[:12]}",
        domain="note",
        target_kind="note",
        operation="update",
        target_id=note.id,
        target_label=label,
        summary=(summary or f"Update note '{label}'").strip()[:500],
        base_snapshot_hash=compute_note_snapshot_hash(note),
        base_updated_at=note.updated_at,
        status="pending",
        changes=changes,
    )
    return proposal, [WorkspaceGmSourceRef(kind="note", id=note.id, label=label)]


def build_note_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    mode: str,
    note_id_or_title: str | None = None,
    summary: str = "",
    title: str | None = None,
    content: str | None = None,
    tags: list[str] | None = None,
    is_starred: bool | None = None,
) -> tuple[WorkspaceGmProposal, list[WorkspaceGmSourceRef]]:
    """Build a create or update checklist proposal for a user note (rejecting `char_note_*`)."""
    norm_mode = mode.strip().lower()
    if norm_mode == "create":
        return _build_note_create_proposal(
            summary=summary, title=title, content=content, tags=tags, is_starred=is_starred
        )
    if norm_mode == "update":
        return _build_note_update_proposal(
            repo,
            user,
            note_id_or_title=note_id_or_title,
            summary=summary,
            title=title,
            content=content,
            tags=tags,
            is_starred=is_starred,
        )
    raise ProposalValidationError("Note mode must be 'create' or 'update'.")


def apply_note_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Verify note concurrency and execute create or update on `user_notes`."""
    fields: dict[str, Any] = {}
    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        if chg.field_path == "title":
            fields["title"] = sanitize_character_markup(str(eff_val or ""), single_line=True).strip()[:200]
        elif chg.field_path == "content":
            fields["content"] = sanitize_character_markup(str(eff_val or ""))
        elif chg.field_path == "tags":
            fields["tags"] = _clean_tags(eff_val)
        elif chg.field_path == "is_starred":
            fields["is_starred"] = bool(eff_val)

    if proposal.operation == "create":
        title_val = fields.get("title", "")
        content_val = fields.get("content", "")
        if not title_val and not content_val.strip():
            raise ProposalValidationError("Cannot create an empty note without title or content.")
        created = repo.create_user_note(
            owner_id=user.id,
            title=title_val,
            content=content_val,
            tags=fields.get("tags", []),
            is_starred=bool(fields.get("is_starred", False)),
        )
        return (False, created.id, created.model_dump())

    if not proposal.target_id or proposal.target_id.startswith("char_note_"):
        raise ProposalValidationError(_CHAR_NOTE_REJECT_MSG)

    orig = repo.get_user_note(proposal.target_id, user.id)
    if orig is None:
        raise ProposalNotFoundError("Note not found or not accessible.")
    if orig.is_character_note:
        raise ProposalValidationError(_CHAR_NOTE_REJECT_MSG)
    if (
        (proposal.base_updated_at and orig.updated_at != proposal.base_updated_at)
        or compute_note_snapshot_hash(orig) != proposal.base_snapshot_hash
    ):
        raise ProposalConflictError(
            "This note changed after the proposal was generated. Ask Neuromancer for a fresh proposal."
        )

    updated = repo.update_user_note(
        orig.id,
        user.id,
        title=fields.get("title"),
        content=fields.get("content"),
        tags=fields.get("tags"),
        is_starred=fields.get("is_starred"),
    )
    if updated is None:
        raise ProposalNotFoundError("Note not found or not accessible.")
    return (False, updated.id, updated.model_dump())
