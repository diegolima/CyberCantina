"""Persona sparse-patch proposal builder and atomic applier for Workspace Neuromancer."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
    compute_persona_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.auth import UserProfile
from app.schemas.character import sanitize_character_markup
from app.schemas.persona import (
    PersonaItemInstance,
    PersonaLoreEntry,
    PersonaRecord,
    PersonaUpdatePayload,
    is_default_persona_id,
)
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

_PERSONA_SCALAR_FIELDS: dict[str, tuple[str, str, bool]] = {
    "name": ("Persona Name", "string", True),
    "tagline": ("Tagline", "string", False),
    "species": ("Species", "string", False),
    "age": ("Age", "string", False),
    "sex": ("Sex / Presentation", "string", False),
    "pronouns": ("Pronouns", "string", False),
    "persona_bio": ("Persona Bio", "multiline", False),
    "build_and_height": ("Height (Metric)", "string", False),
}

_PERSONA_LIST_FIELDS: dict[str, str] = {
    "tags": "Tags",
    "distinctive_features": "Distinctive Features",
}

_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {"portrait_url", "gallery", "physical_appearance", "unsupported_fields"}
)


def _find_persona_owned(repo: CantinaRepository, user: UserProfile, id_or_name: str) -> PersonaRecord:
    q = id_or_name.strip()
    q_cf = q.casefold()
    personas = repo.list_personas(owner_id=user.id)
    match = next((p for p in personas if p.id == q), None)
    if match is None:
        match = next((p for p in personas if p.name.strip().casefold() == q_cf), None)
    if match is None:
        raise ProposalNotFoundError("Persona not found or not accessible.")
    if is_default_persona_id(match.id):
        raise ProposalValidationError(
            "The default 'User' persona is read-only. Clone or create a custom persona before editing."
        )
    return match


def _clean_keyword_list(raw: Any, label: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ProposalValidationError(f"{label} must be a list of text strings.")
    return [
        k
        for k in (sanitize_character_markup(str(item), single_line=True).strip() for item in raw[:30])
        if k
    ]


def _validate_persona_item(
    raw: Any,
    *,
    existing: PersonaItemInstance | None = None,
    assigned_id: str | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Persona item must be a structured object.")
    merged = existing.model_dump() if existing is not None else {}
    for key in ("name", "note", "flags", "lore_id", "is_secret", "trigger_keywords"):
        if key in raw:
            merged[key] = raw[key]
    if existing is not None:
        merged["id"] = existing.id
    elif not str(merged.get("id") or "").strip():
        merged["id"] = assigned_id or f"pitem_{uuid.uuid4().hex[:10]}"
    if "trigger_keywords" in merged:
        merged["trigger_keywords"] = _clean_keyword_list(
            merged.get("trigger_keywords"), "Persona item trigger keywords"
        )
    try:
        item = PersonaItemInstance.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Persona item failed validation.") from exc
    item = item.model_copy(
        update={
            "name": sanitize_character_markup(item.name, single_line=True),
            "note": sanitize_character_markup(item.note, single_line=True),
        }
    )
    if not item.name.strip():
        raise ProposalValidationError("Persona item name cannot be empty.")
    return item.model_dump()


def _validate_persona_lore(
    raw: Any, *, existing: PersonaLoreEntry | None = None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Persona lore entry must be a structured object.")
    merged = existing.model_dump() if existing is not None else {}
    for key in ("title", "content", "is_secret", "trigger_keywords"):
        if key in raw:
            merged[key] = raw[key]
    if existing is not None:
        merged["id"] = existing.id
    elif not str(merged.get("id") or "").strip():
        merged["id"] = f"plore_{uuid.uuid4().hex[:10]}"
    merged["title"] = sanitize_character_markup(str(merged.get("title") or ""), single_line=True).strip()
    merged["content"] = sanitize_character_markup(str(merged.get("content") or "")).strip()
    if "trigger_keywords" in merged:
        merged["trigger_keywords"] = _clean_keyword_list(
            merged.get("trigger_keywords"), "Persona lore trigger keywords"
        )
    try:
        entry = PersonaLoreEntry.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Persona lore entry failed validation.") from exc
    return entry.model_dump()


def _build_persona_item_change(
    persona: PersonaRecord,
    *,
    field: str,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    bucket = persona.equipped if field == "equipped" else persona.inventory
    label_prefix = "Equipped Item" if field == "equipped" else "Inventory Item"
    if op == "add_item":
        after_d = _validate_persona_item(value)
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="add_item",
            label=f"Add {label_prefix}: {after_d['name']}",
            target_id=after_d["id"],
            value_kind="object",
            before=None,
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    existing = next((it for it in bucket if it.id == target_id), None)
    if existing is None:
        raise ProposalNotFoundError(f"Persona item '{target_id}' was not found in {field}.")
    if op == "remove_item":
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="remove_item",
            label=f"Remove {label_prefix}: {existing.name}",
            target_id=existing.id,
            value_kind="object",
            before=existing.model_dump(),
            after=None,
            editable_inline=False,
            rationale=rationale,
        )
    if op == "update_item":
        after_d = _validate_persona_item(value, existing=existing)
        if after_d == existing.model_dump():
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="update_item",
            label=f"Update {label_prefix}: {existing.name}",
            target_id=existing.id,
            value_kind="object",
            before=existing.model_dump(),
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    raise ProposalValidationError(f"Unsupported op '{op}' for {field}.")


def _build_persona_lore_change(
    persona: PersonaRecord,
    *,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    if op == "add_item":
        after_d = _validate_persona_lore(value)
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="lore_entries",
            op="add_item",
            label=f"Add Secret Lore: {after_d['title']}",
            target_id=after_d["id"],
            value_kind="object",
            before=None,
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    existing_lore = next((le for le in persona.lore_entries if le.id == target_id), None)
    if existing_lore is None:
        raise ProposalNotFoundError(f"Persona lore entry '{target_id}' was not found.")
    if op == "remove_item":
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="lore_entries",
            op="remove_item",
            label=f"Remove Secret Lore: {existing_lore.title}",
            target_id=existing_lore.id,
            value_kind="object",
            before=existing_lore.model_dump(),
            after=None,
            editable_inline=False,
            rationale=rationale,
        )
    if op == "update_item":
        after_d = _validate_persona_lore(value, existing=existing_lore)
        if after_d == existing_lore.model_dump():
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="lore_entries",
            op="update_item",
            label=f"Update Secret Lore: {existing_lore.title}",
            target_id=existing_lore.id,
            value_kind="object",
            before=existing_lore.model_dump(),
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    raise ProposalValidationError(f"Unsupported op '{op}' for lore_entries.")


def _build_persona_change(
    persona: PersonaRecord, patch: dict[str, Any], idx: int
) -> WorkspaceGmChangeItem | None:
    field = str(patch.get("field") or "").strip()
    op = str(patch.get("op") or "set").strip()
    value = patch.get("value")
    target_id = str(patch["target_id"]).strip() if patch.get("target_id") else None
    rationale = str(patch.get("rationale") or "").strip()[:240]
    change_id = f"chg_{idx + 1:02d}"

    if field in _FORBIDDEN_FIELDS:
        raise ProposalValidationError(f"Field '{field}' is read-only and cannot be edited here.")
    if field in ("equipped", "inventory"):
        return _build_persona_item_change(
            persona, field=field, op=op, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    if field == "lore_entries":
        return _build_persona_lore_change(
            persona, op=op, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    if op != "set":
        raise ProposalValidationError(f"Field '{field}' only supports 'set' operation.")

    if field == "age_is_secret":
        if not isinstance(value, bool):
            raise ProposalValidationError("'age_is_secret' must be a boolean.")
        if value == bool(persona.age_is_secret):
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="age_is_secret",
            op="set",
            label="Hide Age Initially",
            value_kind="boolean",
            before=bool(persona.age_is_secret),
            after=value,
            editable_inline=False,
            rationale=rationale,
        )

    if field in _PERSONA_SCALAR_FIELDS:
        label, vk, non_empty = _PERSONA_SCALAR_FIELDS[field]
        before_val = str(getattr(persona, field, "") or "")
        clean = sanitize_character_markup(str(value or ""), single_line=(vk == "string"))
        if vk == "string":
            clean = clean.strip()
        if non_empty and not clean.strip():
            raise ProposalValidationError(f"'{label}' cannot be empty.")
        if field == "name" and len(clean) > 100:
            raise ProposalValidationError("Persona Name cannot exceed 100 characters.")
        if field == "tagline" and len(clean) > 200:
            raise ProposalValidationError("Tagline cannot exceed 200 characters.")
        if clean == before_val:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=label,
            value_kind=vk,  # type: ignore[arg-type]
            before=before_val,
            after=clean,
            editable_inline=True,
            rationale=rationale,
        )

    if field in _PERSONA_LIST_FIELDS:
        if not isinstance(value, list):
            raise ProposalValidationError(f"'{field}' must be a list of strings.")
        before_list = list(getattr(persona, field, []) or [])
        clean_list = [
            s
            for s in (sanitize_character_markup(str(x), single_line=True).strip() for x in value)
            if s
        ]
        if clean_list == before_list:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=_PERSONA_LIST_FIELDS[field],
            value_kind="string_list",
            before=before_list,
            after=clean_list,
            editable_inline=True,
            rationale=rationale,
        )

    raise ProposalValidationError(f"Unsupported Persona field '{field}'.")


def build_persona_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    id_or_name: str,
    summary: str,
    patches: list[dict[str, Any]],
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate Persona sparse patches and construct a batched checklist proposal."""
    if not patches:
        raise ProposalValidationError("At least one change patch is required.")
    if len(patches) > MAX_CHANGES_PER_PROPOSAL:
        raise ProposalValidationError(f"Too many patches (max {MAX_CHANGES_PER_PROPOSAL}).")

    persona = _find_persona_owned(repo, user, id_or_name)
    changes: list[WorkspaceGmChangeItem] = []
    for idx, patch in enumerate(patches):
        if not isinstance(patch, dict):
            raise ProposalValidationError("Each patch entry must be an object.")
        item = _build_persona_change(persona, patch, idx)
        if item is not None:
            changes.append(item)

    if not changes:
        raise ProposalValidationError("Proposed edits matched existing values (no changes needed).")

    proposal = WorkspaceGmProposal(
        proposal_id=f"pprop_{uuid.uuid4().hex[:12]}",
        domain="asset",
        target_kind="persona",
        operation="update",
        target_id=persona.id,
        target_label=persona.name,
        summary=(summary or f"Proposed updates to {persona.name}").strip()[:500],
        will_fork_cow=False,
        campaigns_using=0,
        base_snapshot_hash=compute_persona_snapshot_hash(persona),
        base_updated_at=persona.updated_at,
        status="pending",
        changes=changes,
    )
    src = WorkspaceGmSourceRef(kind="persona", id=persona.id, label=persona.name)
    return proposal, src


def apply_persona_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Verify optimistic concurrency and apply selected Persona changes atomically."""
    if not proposal.target_id:
        raise ProposalValidationError("Proposal is missing target Persona ID.")
    if is_default_persona_id(proposal.target_id):
        raise ProposalValidationError(
            "The default 'User' persona is read-only. Clone or create a custom persona first."
        )
    orig = repo.get_persona(proposal.target_id, owner_id=user.id)
    if orig is None:
        raise ProposalNotFoundError("Persona not found or not accessible.")
    if (
        (proposal.base_updated_at and orig.updated_at != proposal.base_updated_at)
        or compute_persona_snapshot_hash(orig) != proposal.base_snapshot_hash
    ):
        raise ProposalConflictError(
            "This persona changed after the proposal was generated. Ask Neuromancer for a fresh proposal."
        )

    patch_kwargs: dict[str, Any] = {
        "equipped": [it.model_dump() for it in orig.equipped],
        "inventory": [it.model_dump() for it in orig.inventory],
        "lore_entries": [le.model_dump() for le in orig.lore_entries],
    }

    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        fp = chg.field_path
        if fp == "age_is_secret":
            patch_kwargs["age_is_secret"] = bool(eff_val)
        elif fp in _PERSONA_SCALAR_FIELDS:
            clean = sanitize_character_markup(
                str(eff_val or ""), single_line=(_PERSONA_SCALAR_FIELDS[fp][1] == "string")
            )
            if _PERSONA_SCALAR_FIELDS[fp][1] == "string":
                clean = clean.strip()
            if _PERSONA_SCALAR_FIELDS[fp][2] and not clean.strip():
                raise ProposalValidationError(f"{_PERSONA_SCALAR_FIELDS[fp][0]} cannot be empty.")
            if fp == "name" and len(clean) > 100:
                raise ProposalValidationError("Persona Name cannot exceed 100 characters.")
            if fp == "tagline" and len(clean) > 200:
                raise ProposalValidationError("Tagline cannot exceed 200 characters.")
            patch_kwargs[fp] = clean
        elif fp in _PERSONA_LIST_FIELDS:
            patch_kwargs[fp] = [
                s
                for s in (sanitize_character_markup(str(x), single_line=True).strip() for x in (eff_val or []))
                if s
            ]
        elif fp in ("equipped", "inventory"):
            bucket: list[dict[str, Any]] = patch_kwargs[fp]
            if chg.op == "remove_item":
                bucket[:] = [it for it in bucket if it.get("id") != chg.target_id]
            elif chg.op == "add_item":
                bucket.append(_validate_persona_item(eff_val, assigned_id=chg.target_id))
            elif chg.op == "update_item":
                idx = next((i for i, it in enumerate(bucket) if it.get("id") == chg.target_id), None)
                if idx is None:
                    raise ProposalConflictError("Target persona item no longer exists.")
                bucket[idx] = _validate_persona_item(
                    eff_val, existing=PersonaItemInstance.model_validate(bucket[idx])
                )
        elif fp == "lore_entries":
            entries: list[dict[str, Any]] = patch_kwargs["lore_entries"]
            if chg.op == "remove_item":
                entries[:] = [le for le in entries if le.get("id") != chg.target_id]
            elif chg.op == "add_item":
                entries.append(_validate_persona_lore(eff_val))
            elif chg.op == "update_item":
                idx = next((i for i, le in enumerate(entries) if le.get("id") == chg.target_id), None)
                if idx is None:
                    raise ProposalConflictError("Target persona lore entry no longer exists.")
                entries[idx] = _validate_persona_lore(
                    eff_val, existing=PersonaLoreEntry.model_validate(entries[idx])
                )

    try:
        payload = PersonaUpdatePayload.model_validate(patch_kwargs)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Selected Persona updates failed validation.") from exc

    updated = repo.update_persona(orig.id, payload, owner_id=user.id)
    return (False, updated.id, updated.model_dump())
