"""Collection build/apply helpers for Character sparse-patch proposals (items, voice_anchors, memory_shards)."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
)
from app.schemas.character import (
    CharacterRecord,
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
    sanitize_character_markup,
)
from app.schemas.workspace_gm import WorkspaceGmChangeItem


def parse_index_target(target_id: str | None, prefix: str, length: int) -> int:
    """Parse `<prefix><idx>` slot selector and validate bounds."""
    if not target_id or not target_id.startswith(prefix):
        raise ProposalNotFoundError(f"Target '{target_id}' was not found.")
    try:
        idx = int(target_id[len(prefix) :])
    except ValueError as exc:
        raise ProposalNotFoundError(f"Target '{target_id}' was not found.") from exc
    if idx < 0 or idx >= length:
        raise ProposalNotFoundError(f"Target '{target_id}' was not found.")
    return idx


def _validate_item_lore_link(repo: CantinaRepository, char: CharacterRecord, lore_id: str | None) -> None:
    if not lore_id:
        return
    if not char.world_id:
        raise ProposalValidationError("Cannot link a world artifact because this character has no world_id.")
    try:
        world = repo.get_world(char.world_id, base_only=True)
    except KeyError as exc:
        raise ProposalValidationError("Linked world was not found for artifact validation.") from exc
    valid = any(ln.id == lore_id and ln.category == "artifact" for ln in world.lore_nodes)
    if not valid:
        raise ProposalValidationError("Item lore_id must reference an existing 'artifact' node in this world.")


def _validate_item(
    repo: CantinaRepository, char: CharacterRecord, raw: Any, *, existing: ItemInstance | None = None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Item entry must be a structured object.")
    merged = existing.model_dump() if existing is not None else {}
    for key in ("name", "note", "directives", "flags", "lore_id"):
        if key in raw:
            merged[key] = raw[key]
    if existing is not None:
        merged["id"] = existing.id
    elif not str(merged.get("id") or "").strip():
        merged["id"] = f"item_{uuid.uuid4().hex[:10]}"
    try:
        item = ItemInstance.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Item entry failed validation.") from exc
    item = item.model_copy(
        update={
            "name": sanitize_character_markup(item.name, single_line=True),
            "note": sanitize_character_markup(item.note, single_line=True),
            "directives": sanitize_character_markup(item.directives, single_line=True)[:300],
        }
    )
    if not item.name.strip():
        raise ProposalValidationError("Item name cannot be empty.")
    _validate_item_lore_link(repo, char, item.lore_id)
    return item.model_dump()


def _validate_voice_anchor(raw: Any, *, existing: VoiceAnchor | None = None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Voice anchor must be a structured object.")
    ctx = sanitize_character_markup(
        str(raw.get("context") if "context" in raw else (existing.context if existing else "")),
        single_line=True,
    ).strip()
    snip = sanitize_character_markup(
        str(raw.get("snippet") if "snippet" in raw else (existing.snippet if existing else "")),
        preserve_italics=True,
    ).strip()
    if not ctx or not snip:
        raise ProposalValidationError("Voice anchor requires both non-empty 'context' and 'snippet'.")
    return VoiceAnchor(context=ctx, snippet=snip).model_dump()


def _validate_memory_shard(
    raw: Any, *, existing: MemoryShard | None = None, assigned_id: str | None = None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Memory shard must be a structured object.")
    merged = existing.model_dump() if existing is not None else {}
    for key in ("title", "content", "keywords", "emotional_weight"):
        if key in raw:
            merged[key] = raw[key]
    if existing is not None:
        merged["id"] = existing.id or assigned_id
    else:
        merged["id"] = assigned_id or f"shard_{uuid.uuid4().hex[:10]}"
        merged["origin"] = "backstory"
    merged["title"] = sanitize_character_markup(str(merged.get("title") or ""), single_line=True).strip()
    merged["content"] = sanitize_character_markup(str(merged.get("content") or "")).strip()
    if not merged["title"] or not merged["content"]:
        raise ProposalValidationError("Memory shard requires both 'title' and 'content'.")
    raw_kw = merged.get("keywords")
    if raw_kw is None:
        clean_kw: list[str] = []
    elif isinstance(raw_kw, list):
        clean_kw = [
            k
            for k in (sanitize_character_markup(str(kw), single_line=True).strip() for kw in raw_kw[:30])
            if k
        ]
    else:
        raise ProposalValidationError("Memory shard keywords must be a list of strings.")
    merged["keywords"] = clean_kw
    try:
        shard = MemoryShard.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Memory shard failed validation.") from exc
    return shard.model_dump()


def _find_memory_shard(
    shards: list[MemoryShard], target_id: str | None
) -> tuple[int, MemoryShard, str]:
    if not target_id:
        raise ProposalNotFoundError("Missing memory shard target_id.")
    for idx, sh in enumerate(shards):
        if sh.id and sh.id == target_id:
            return idx, sh, sh.id
    if target_id.startswith("shard_idx_"):
        idx = parse_index_target(target_id, "shard_idx_", len(shards))
        sh = shards[idx]
        return idx, sh, sh.id or target_id
    raise ProposalNotFoundError(f"Memory shard '{target_id}' was not found.")


def _build_item_collection_change(
    repo: CantinaRepository,
    char: CharacterRecord,
    *,
    field: str,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    bucket = char.equipped if field == "equipped" else char.inventory
    label_prefix = "Equipped Item" if field == "equipped" else "Inventory Item"
    if op == "add_item":
        after_d = _validate_item(repo, char, value)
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
        raise ProposalNotFoundError(f"Item '{target_id}' was not found in {field}.")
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
        after_d = _validate_item(repo, char, value, existing=existing)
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


def _build_voice_anchor_change(
    char: CharacterRecord,
    *,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    if op == "add_item":
        after_d = _validate_voice_anchor(value)
        syn_id = f"va_new_{uuid.uuid4().hex[:6]}"
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="voice_anchors",
            op="add_item",
            label=f"Add Voice Anchor: {after_d['context']}",
            target_id=syn_id,
            value_kind="object",
            before=None,
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    idx = parse_index_target(target_id, "va_", len(char.voice_anchors))
    existing_va = char.voice_anchors[idx]
    canonical_id = f"va_{idx}"
    if op == "remove_item":
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="voice_anchors",
            op="remove_item",
            label=f"Remove Voice Anchor: {existing_va.context}",
            target_id=canonical_id,
            value_kind="object",
            before=existing_va.model_dump(),
            after=None,
            editable_inline=False,
            rationale=rationale,
        )
    if op == "update_item":
        after_d = _validate_voice_anchor(value, existing=existing_va)
        if after_d == existing_va.model_dump():
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="voice_anchors",
            op="update_item",
            label=f"Update Voice Anchor: {existing_va.context}",
            target_id=canonical_id,
            value_kind="object",
            before=existing_va.model_dump(),
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    raise ProposalValidationError(f"Unsupported op '{op}' for voice_anchors.")


def _build_memory_shard_change(
    char: CharacterRecord,
    *,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    if op == "add_item":
        after_d = _validate_memory_shard(value)
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="memory_shards",
            op="add_item",
            label=f"Add Memory Shard: {after_d['title']}",
            target_id=after_d["id"],
            value_kind="object",
            before=None,
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    _shard_idx, existing_ms, resolved_id = _find_memory_shard(char.memory_shards, target_id)
    if op == "remove_item":
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="memory_shards",
            op="remove_item",
            label=f"Remove Memory Shard: {existing_ms.title}",
            target_id=resolved_id,
            value_kind="object",
            before=existing_ms.model_dump(),
            after=None,
            editable_inline=False,
            rationale=rationale,
        )
    if op == "update_item":
        after_d = _validate_memory_shard(value, existing=existing_ms, assigned_id=resolved_id)
        if after_d == existing_ms.model_dump():
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="memory_shards",
            op="update_item",
            label=f"Update Memory Shard: {existing_ms.title}",
            target_id=resolved_id,
            value_kind="object",
            before=existing_ms.model_dump(),
            after=after_d,
            editable_inline=True,
            rationale=rationale,
        )
    raise ProposalValidationError(f"Unsupported op '{op}' for memory_shards.")


def build_collection_change(
    repo: CantinaRepository,
    char: CharacterRecord,
    *,
    field: str,
    op: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    """Build a collection item change (equipped, inventory, voice_anchors, memory_shards)."""
    if field in ("equipped", "inventory"):
        return _build_item_collection_change(
            repo,
            char,
            field=field,
            op=op,
            value=value,
            target_id=target_id,
            rationale=rationale,
            change_id=change_id,
        )
    if field == "voice_anchors":
        return _build_voice_anchor_change(
            char, op=op, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    if field == "memory_shards":
        return _build_memory_shard_change(
            char, op=op, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    raise ProposalValidationError(f"Unsupported collection '{field}'.")


def apply_item_bucket_edit(
    repo: CantinaRepository,
    orig: CharacterRecord,
    bucket: list[dict[str, Any]],
    chg: WorkspaceGmChangeItem,
    eff_val: Any,
) -> None:
    """Apply an equipped or inventory item edit into serialized dict list."""
    if chg.op == "remove_item":
        bucket[:] = [it for it in bucket if it.get("id") != chg.target_id]
        return
    if chg.op == "add_item":
        bucket.append(_validate_item(repo, orig, eff_val))
        return
    if chg.op == "update_item":
        idx = next((i for i, it in enumerate(bucket) if it.get("id") == chg.target_id), None)
        if idx is None:
            raise ProposalConflictError("Target item no longer exists.")
        bucket[idx] = _validate_item(repo, orig, eff_val, existing=ItemInstance.model_validate(bucket[idx]))


def apply_voice_anchor_slot_edit(
    slots: list[tuple[int | None, dict[str, Any]]],
    orig_anchors: list[VoiceAnchor],
    chg: WorkspaceGmChangeItem,
    eff_val: Any,
) -> None:
    """Apply a voice anchor add/update/remove via original-index slot tracking."""
    if chg.op == "add_item":
        slots.append((None, _validate_voice_anchor(eff_val)))
        return
    orig_idx = parse_index_target(chg.target_id, "va_", len(orig_anchors))
    slot_pos = next((i for i, (s_idx, _) in enumerate(slots) if s_idx == orig_idx), None)
    if slot_pos is None or slots[slot_pos][1] != chg.before:
        raise ProposalConflictError("Target voice anchor changed before apply.")
    if chg.op == "remove_item":
        slots.pop(slot_pos)
    elif chg.op == "update_item":
        slots[slot_pos] = (
            orig_idx,
            _validate_voice_anchor(eff_val, existing=VoiceAnchor.model_validate(slots[slot_pos][1])),
        )


def apply_memory_shard_edit(
    shards: list[dict[str, Any]], chg: WorkspaceGmChangeItem, eff_val: Any
) -> None:
    """Apply a memory shard add/update/remove."""
    if chg.op == "add_item":
        shards.append(_validate_memory_shard(eff_val, assigned_id=chg.target_id))
        return
    idx = next((i for i, s in enumerate(shards) if s.get("id") == chg.target_id), None)
    if idx is None and chg.target_id and chg.target_id.startswith("shard_idx_"):
        idx = parse_index_target(chg.target_id, "shard_idx_", len(shards))
    if idx is None:
        raise ProposalConflictError("Target memory shard no longer exists.")
    if chg.op == "remove_item":
        shards.pop(idx)
    elif chg.op == "update_item":
        shards[idx] = _validate_memory_shard(
            eff_val,
            existing=MemoryShard.model_validate(shards[idx]),
            assigned_id=chg.target_id,
        )
