"""Hold-only NPC item handling directives formatters for Phase 3 Cognition and Zone 4 Ephemeral."""

from __future__ import annotations

from collections.abc import Sequence

from app.schemas.character import ItemInstance, coerce_item_list, sanitize_character_markup


def collect_npc_item_directives(
    equipped: Sequence[ItemInstance | object],
    inventory: Sequence[ItemInstance | object],
) -> list[tuple[str, str]]:
    """Return `(item_name, clean_directives)` pairs for held items with non-empty directives."""
    entries: list[tuple[str, str]] = []
    for item in coerce_item_list([*equipped, *inventory]):
        raw_dir = getattr(item, "directives", "") or ""
        clean_dir = sanitize_character_markup(str(raw_dir).strip(), single_line=True)[:300]
        if not clean_dir:
            continue
        clean_name = sanitize_character_markup(item.name.strip(), single_line=True)[:160] or item.name
        entries.append((clean_name, clean_dir))
    return entries


def _is_player_controlled(
    character_id: str | None,
    primary_target_id: str | None,
) -> bool:
    cid = (character_id or "").strip()
    pid = (primary_target_id or "").strip()
    return bool(cid and pid and cid == pid)


def format_cognition_item_directives_block(
    equipped: Sequence[ItemInstance | object],
    inventory: Sequence[ItemInstance | object],
    *,
    character_id: str | None = None,
    primary_target_id: str | None = None,
) -> str:
    """Format held NPC item directives for Phase 3 Cognition prompts (empty if none or player-controlled)."""
    if _is_player_controlled(character_id, primary_target_id):
        return ""
    entries = collect_npc_item_directives(equipped, inventory)
    if not entries:
        return ""
    lines = "\n".join(f"  * [{name}]: {directive}" for name, directive in entries)
    return f"- [Item Handling Directives]:\n{lines}\n"


def format_zone4_speaker_item_directives_block(
    equipped: Sequence[ItemInstance | object],
    inventory: Sequence[ItemInstance | object],
    *,
    character_id: str | None = None,
    primary_target_id: str | None = None,
    indent: str = "    ",
) -> str:
    """Format held NPC item directives as an `<item_directives>` block for Zone 4 Ephemeral."""
    if _is_player_controlled(character_id, primary_target_id):
        return ""
    entries = collect_npc_item_directives(equipped, inventory)
    if not entries:
        return ""
    inner = "\n".join(f"{indent}  - [{name}]: {directive}" for name, directive in entries)
    return f"{indent}<item_directives>\n{inner}\n{indent}</item_directives>\n"


def format_zone4_inline_item_directives_suffix(
    equipped: Sequence[ItemInstance | object],
    inventory: Sequence[ItemInstance | object],
    *,
    character_id: str | None = None,
    primary_target_id: str | None = None,
) -> str:
    """Format compact inline item directives suffix for `<other_characters_in_room>` entries."""
    if _is_player_controlled(character_id, primary_target_id):
        return ""
    entries = collect_npc_item_directives(equipped, inventory)
    if not entries:
        return ""
    joined = "; ".join(f"[{name}]: {directive}" for name, directive in entries)
    return f" | Item Directives: {joined}"
