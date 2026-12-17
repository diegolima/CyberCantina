"""Conditional Step-2 structured Inventory Clerk (single owner of item mutations)."""

from __future__ import annotations

from collections.abc import Sequence
import copy
import inspect
import logging
import re
from typing import Any

from app.config import settings
from app.engine.character_agent import (
    _GENERIC_ITEM_ADJECTIVES,
    _extract_scoped_heuristic_inventory,
    clean_equipped_display_label,
    extract_scoped_heuristic_consumed_items,
    match_best_item_instance,
)
from app.engine.clerk.context import ClerkTurnContext, resolve_clerk_llm_client
from app.engine.clerk.inventory_custody import CustodyState, collect_custody_state
from app.engine.clerk.inventory_reconcile import (
    InventoryPreviewIssues,
    preview_inventory_ops_for_retry,
)
from app.engine.clerk.item_transfers import (
    build_previous_turn_disambiguation_block,
    extract_heuristic_item_transfers,
)
from app.engine.llm_client import ContentFilterBlockedError, prepare_structured_json_schema
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import get_default_prompt, render_template
from app.schemas.character import CharacterStateSnapshot, ItemInstance, normalize_item_key
from app.schemas.persona import PersonaItemInstance
from app.schemas.turn import InventoryClerkDelta, InventoryOpKind, InventoryOperationSpec, PreTurnAnalysis
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

_STRONG_ITEM_VERB_RE = re.compile(
    r"\b(?:took|takes|take|taking|handed|hands|hand|handing|gave|gives|give|giving|"
    r"passed|passes|pass|passing|tossed|tosses|toss|tossing|slipped|slips|slip|slipping|"
    r"snatched|snatches|snatch|snatching|grabbed|grabs|grab|grabbing|"
    r"stole|steals|steal|stealing|pickpocketed|pickpockets|pickpocketing|"
    r"dropped|drops|drop|dropping|discarded|discard|discarding|"
    r"drank|drinks|drink|drinking|ate|eats|eat|eating|swallowed|swallow|swallowing|"
    r"consumed|consumes|consume|consuming|pocketed|pockets|pocket|pocketing|"
    r"collected|collect|collecting|equipped|equips|equip|equipping|"
    r"drew|draws|draw|drawing|unsheathed|unsheathe|unsheathing|"
    r"unholstered|unholster|unholstering|donned|don|donning|"
    r"sheathed|sheathe|sheathing|holstered|holster|holstering|"
    r"unequipped|unequip|unequipping|stowed|stow|stowing|"
    r"bought|buy|buying|purchased|purchase|purchasing|"
    r"seized|seize|seizing|wrested|wrest|wresting|offered|offer|offering|"
    r"slid|slide|sliding|placed|place|placing|acquired|acquire|acquiring|"
    r"picked up|picking up|put on|putting on|strapped on|strapping on|"
    r"took off|taking off|put away|putting away|used up|using up|"
    r"set down|setting down|handed over|handing over|passed over|passing over|retrieved|retrieve|retrieving|wielded|wield|wielding|downed|sipped)\b",
    re.IGNORECASE,
)
_GRAB_ROLL_RE = re.compile(
    r"\b(?:steal|snatch|grab|wrest|disarm|pickpocket|loot|take|yank|swipe)\b",
    re.IGNORECASE,
)
_OFFLINE_CONSUME_RE = re.compile(
    r"\b(?:drank|ate|swallowed|consumed|used up|downed|sipped|popped)\b",
    re.IGNORECASE,
)
_OFFLINE_EQUIP_RE = re.compile(
    r"\b(?:equipped|drew|unsheathed|unholstered|donned|put on|strapped on|wielded)\b",
    re.IGNORECASE,
)
_OFFLINE_UNEQUIP_RE = re.compile(
    r"\b(?:unequipped|sheathed|holstered|took off|stowed|put away)\b",
    re.IGNORECASE,
)
_OFFLINE_CLAIM_PROP_RE = re.compile(
    r"\b(?:picked up|took|grabbed|pocketed|collected|retrieved|snatched)\b",
    re.IGNORECASE,
)
_STOP_ITEM_TOKENS = frozenset({"the", "a", "an", "my", "your", "his", "her", "their", "its", "of", "and", "or", "with"})


def _find_matching_item[ItemT: (ItemInstance, PersonaItemInstance)](
    candidates: Sequence[ItemT], raw_query: str
) -> ItemT | None:
    if not candidates or not raw_query.strip():
        return None
    item_candidates = [
        it if isinstance(it, ItemInstance) else ItemInstance.model_validate(it.model_dump())
        for it in candidates
    ]
    idx = match_best_item_instance(item_candidates, raw_query)
    if idx is None or idx < 0 or idx >= len(candidates):
        return None
    return candidates[idx]


def _has_legacy_char_delta_items(ctx: ClerkTurnContext) -> bool:
    for delta in ctx.char_deltas.values():
        if (
            delta.items_equipped
            or delta.items_unequipped
            or delta.items_obtained
            or delta.items_removed
            or delta.items_consumed
        ):
            return True
    return False


def _has_grab_or_theft_roll(ctx: ClerkTurnContext) -> bool:
    pre_turn = ctx.completed_turn.pre_turn
    if pre_turn is None:
        return False
    for roll in pre_turn.room_mechanics_rolls():
        desc = f"{roll.action_description} {roll.skill_or_approach}"
        if _GRAB_ROLL_RE.search(desc):
            return True
    return False


def _tracked_item_tokens(ctx: ClerkTurnContext, custody: CustodyState) -> set[str]:
    excluded = _STOP_ITEM_TOKENS | _GENERIC_ITEM_ADJECTIVES
    tokens: set[str] = set()
    for items_map in custody.holder_items.values():
        for item, _ in items_map.values():
            norm = normalize_item_key(item.name)
            for tok in norm.split():
                if len(tok) >= 3 and tok not in excluded:
                    tokens.add(tok)
    for prop in ctx.visible_room_props:
        norm = normalize_item_key(prop.name)
        for tok in norm.split():
            if len(tok) >= 3 and tok not in excluded:
                tokens.add(tok)
    return tokens


def should_run_inventory_clerk(ctx: ClerkTurnContext) -> bool:
    """Gate Step-2 Inventory Clerk via world_delta.items_changed, conjunctive safety net, and legacy mock guard."""
    if ctx.is_narrator_turn or ctx.is_static_describe:
        return False
    if getattr(ctx.world_delta, "item_transfers", None) or getattr(ctx.world_delta, "claimed_props", None):
        return False
    if not bool(getattr(ctx.world_delta, "items_changed", False)) and _has_legacy_char_delta_items(ctx):
        return False
    if bool(getattr(ctx.world_delta, "items_changed", False)):
        return True
    if _has_grab_or_theft_roll(ctx):
        return True

    cog_lines: list[str] = []
    for ch in ctx.scene_characters:
        cog = (ctx.completed_turn.cognitions or {}).get(ch.id)
        if cog is not None:
            if getattr(cog, "want", ""):
                cog_lines.append(str(cog.want))
            if getattr(cog, "plan", ""):
                cog_lines.append(str(cog.plan))
    combined = f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}\n" + "\n".join(cog_lines)
    if not _STRONG_ITEM_VERB_RE.search(combined):
        return False

    custody = collect_custody_state(ctx)
    tracked_tokens = _tracked_item_tokens(ctx, custody)
    if not tracked_tokens:
        return False
    words = set(re.findall(r"[a-z0-9]{3,}", combined.lower()))
    return bool(words & tracked_tokens)


def _nullable_enum_prop(values: list[str], original: dict[str, Any]) -> dict[str, Any]:
    desc = str(original.get("description") or "")
    out: dict[str, Any]
    if values:
        out = {"anyOf": [{"type": "string", "enum": values}, {"type": "null"}]}
    else:
        out = {"type": "null"}
    if desc:
        out["description"] = desc
    return out


def build_inventory_clerk_json_schema(ctx: ClerkTurnContext) -> dict[str, Any]:
    """Build dynamic per-turn JSON Schema for InventoryClerkDelta with valid ID enums and no empty enums."""
    custody = collect_custody_state(ctx)
    valid_holders: list[str] = []
    if "player" in custody.valid_holders:
        valid_holders.append("player")
    for ch in ctx.scene_characters:
        if ch.id in custody.valid_holders and ch.id not in valid_holders:
            valid_holders.append(ch.id)

    held_item_ids: list[str] = list(
        dict.fromkeys(
            it.id
            for holder_id in valid_holders
            for it, _ in custody.holder_items.get(holder_id, {}).values()
        )
    )
    non_perm_item_ids: list[str] = list(
        dict.fromkeys(
            it.id
            for holder_id in valid_holders
            for it, _ in custody.holder_items.get(holder_id, {}).values()
            if "permanent" not in it.flags
        )
    )
    prop_ids: list[str] = list(dict.fromkeys(p.id for p in ctx.visible_room_props if p.id))

    allowed_ops: list[InventoryOpKind] = []
    if len(valid_holders) >= 2 and non_perm_item_ids:
        allowed_ops.append("transfer")
    if prop_ids and valid_holders:
        allowed_ops.append("claim_prop")
    if non_perm_item_ids and valid_holders:
        allowed_ops.extend(["drop", "consume"])
    if held_item_ids and valid_holders:
        allowed_ops.extend(["equip", "unequip"])
    allowed_ops.append("acquire_new")

    schema = copy.deepcopy(prepare_structured_json_schema(InventoryClerkDelta))
    op_spec = (
        (((schema.get("properties") or {}).get("operations") or {}).get("items") or {}).get(
            "properties"
        )
        or ((schema.get("$defs") or {}).get("InventoryOperationSpec") or {}).get("properties")
    )
    if isinstance(op_spec, dict):
        if isinstance(op_spec.get("op"), dict):
            op_spec["op"]["enum"] = list(allowed_ops)
        for holder_key in ("holder_id", "from_holder_id", "to_holder_id"):
            if isinstance(op_spec.get(holder_key), dict):
                holder_choices = (
                    valid_holders
                    if holder_key == "holder_id" or len(valid_holders) >= 2
                    else []
                )
                op_spec[holder_key] = _nullable_enum_prop(holder_choices, op_spec[holder_key])
        if isinstance(op_spec.get("item_id"), dict):
            op_spec["item_id"] = _nullable_enum_prop(held_item_ids, op_spec["item_id"])
        if isinstance(op_spec.get("prop_id"), dict):
            op_spec["prop_id"] = _nullable_enum_prop(prop_ids, op_spec["prop_id"])
    return schema


def build_inventory_clerk_prompt(ctx: ClerkTurnContext) -> tuple[str, str]:
    """Build system and user prompts for the Step-2 Inventory Clerk."""
    custody = collect_custody_state(ctx)
    char_name = ctx.character.name if ctx.character is not None else "Narrator"
    system_prompt = render_template(
        ctx.inventory_prompt_template or get_default_prompt("clerk_inventory_system"),
        character_name=char_name,
    )

    holder_sections: list[str] = []
    if "player" in custody.valid_holders:
        p_label = f"'player' ({custody.holder_names.get('player', 'Player')})"
        p_lines = [
            f"  - id='{it.id}': {it.name} [{bucket}]" + (" [permanent]" if "permanent" in it.flags else "")
            for it, bucket in custody.holder_items.get("player", {}).values()
        ]
        holder_sections.append(f"{p_label}:\n" + ("\n".join(p_lines) if p_lines else "  (no items)"))

    for c in ctx.scene_characters:
        if c.id not in custody.valid_holders:
            continue
        aliases_txt = f" [aliases: {', '.join(c.address_aliases[:4])}]" if c.address_aliases else ""
        n_label = f"'{c.id}' ({c.name}{aliases_txt})"
        n_lines = [
            f"  - id='{it.id}': {it.name} [{bucket}]" + (" [permanent]" if "permanent" in it.flags else "")
            for it, bucket in custody.holder_items.get(c.id, {}).values()
        ]
        holder_sections.append(f"{n_label}:\n" + ("\n".join(n_lines) if n_lines else "  (no items)"))

    prop_lines = [
        f"- id='{p.id}': {p.name}" + (f" — {p.note[:160]}" if p.note else "")
        for p in ctx.visible_room_props
    ]
    props_block = "\n".join(prop_lines) if prop_lines else "(none)"

    cog_lines: list[str] = []
    for c in ctx.scene_characters:
        cog = (ctx.completed_turn.cognitions or {}).get(c.id)
        if cog is None:
            continue
        parts: list[str] = []
        if getattr(cog, "want", ""):
            parts.append(f"want={str(cog.want)[:160]}")
        if getattr(cog, "plan", ""):
            parts.append(f"plan={str(cog.plan)[:160]}")
        if parts:
            cog_lines.append(f"- {c.name} (id='{c.id}'): " + "; ".join(parts))
    cognition_block = "\n".join(cog_lines) if cog_lines else "(none)"

    pre_turn = ctx.completed_turn.pre_turn
    roll_lines = (
        [
            f"- actor={r.character_name or r.character_id or 'player'} role={r.check_role} outcome={r.outcome_tier}: {r.action_description[:140]}"
            for r in pre_turn.room_mechanics_rolls()
        ]
        if pre_turn is not None
        else []
    )
    rolls_block = "\n".join(roll_lines) if roll_lines else "(none)"
    prev_block = build_previous_turn_disambiguation_block(ctx.prior_branch_turns)
    speaker_label = ctx.character.name if ctx.character is not None else "Narrator"

    user_prompt = (
        f"Current Location: {ctx.active_location.name} (id='{ctx.active_location.id}')\n\n"
        f"Holders & Current Held Items (exact IDs):\n" + "\n".join(holder_sections) + "\n\n"
        f"Visible Unclaimed Room Props:\n{props_block}\n\n"
        f"Scene NPC Internal Intent (private — do NOT transfer unless acted in prose):\n{cognition_block}\n\n"
        f"Mechanics Rolls This Turn:\n{rolls_block}\n"
        f"{prev_block}\n"
        f"User Message: {ctx.completed_turn.user_message}\n"
        f"{speaker_label} Response:\n{ctx.completed_turn.raw_prose}"
    )
    return system_prompt, user_prompt


def _extract_player_heuristic_ops(ctx: ClerkTurnContext, custody: CustodyState) -> list[InventoryOperationSpec]:
    ops: list[InventoryOperationSpec] = []
    if "player" not in custody.valid_holders:
        return ops
    text = f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}"
    p_items = [it for it, _ in custody.holder_items.get("player", {}).values()]
    p_inv_only = [it for it, b in custody.holder_items.get("player", {}).values() if b == "inventory"]
    p_eq_only = [it for it, b in custody.holder_items.get("player", {}).values() if b == "equipped"]

    for seg in re.split(r"(?<=[.!?])\s+|\n+", text):
        s = seg.strip()
        if not s:
            continue
        if _OFFLINE_CONSUME_RE.search(s) and p_items:
            matched = _find_matching_item(p_items, s)
            if matched is not None and "permanent" not in matched.flags:
                ops.append(InventoryOperationSpec(op="consume", holder_id="player", item_id=matched.id))
                continue
        if _OFFLINE_EQUIP_RE.search(s) and p_inv_only:
            matched = _find_matching_item(p_inv_only, s)
            if matched is not None:
                ops.append(InventoryOperationSpec(op="equip", holder_id="player", item_id=matched.id))
                continue
        if _OFFLINE_UNEQUIP_RE.search(s) and p_eq_only:
            matched = _find_matching_item(p_eq_only, s)
            if matched is not None:
                ops.append(InventoryOperationSpec(op="unequip", holder_id="player", item_id=matched.id))
                continue
        if _OFFLINE_CLAIM_PROP_RE.search(s) and ctx.visible_room_props:
            s_low = s.lower()
            for prop in ctx.visible_room_props:
                if prop.name.strip() and normalize_item_key(prop.name) in s_low:
                    ops.append(InventoryOperationSpec(op="claim_prop", holder_id="player", prop_id=prop.id))
    return ops


def _extract_npc_heuristic_ops(ctx: ClerkTurnContext, custody: CustodyState) -> list[InventoryOperationSpec]:
    ops: list[InventoryOperationSpec] = []
    present = list(ctx.scene_characters)
    for ch in ctx.scene_characters:
        if ch.id not in custody.valid_holders:
            continue
        held_eq = [
            it if isinstance(it, ItemInstance) else ItemInstance(**it.model_dump())
            for it, b in custody.holder_items.get(ch.id, {}).values()
            if b == "equipped"
        ]
        held_inv = [
            it if isinstance(it, ItemInstance) else ItemInstance(**it.model_dump())
            for it, b in custody.holder_items.get(ch.id, {}).values()
            if b == "inventory"
        ]
        snap = ctx.prev_states_by_char.get(ch.id) or CharacterStateSnapshot(
            character_id=ch.id,
            turn_id=ctx.completed_turn.id,
            current_location_id=ctx.active_location.id,
            mood_label="Neutral",
            active_want="",
            active_plan="",
            equipped=held_eq,
            inventory=held_inv,
        )
        is_speaker = ctx.character is not None and ctx.character.id == ch.id
        consumed_labels = extract_scoped_heuristic_consumed_items(
            character=ch,
            is_active_speaker=is_speaker,
            present_characters=present,
            user_message=ctx.completed_turn.user_message,
            raw_prose=ctx.completed_turn.raw_prose,
            prev_state=snap,
        )
        all_npc_items = [*held_eq, *held_inv]
        consumed_ids: set[str] = set()
        for lbl in consumed_labels:
            m = _find_matching_item(all_npc_items, lbl)
            if m is not None and m.id not in consumed_ids:
                consumed_ids.add(m.id)
                ops.append(InventoryOperationSpec(op="consume", holder_id=ch.id, item_id=m.id))
        eq_l, uneq_l, obt_l, rem_l = _extract_scoped_heuristic_inventory(
            character=ch,
            is_active_speaker=is_speaker,
            present_characters=present,
            user_message=ctx.completed_turn.user_message,
            raw_prose=ctx.completed_turn.raw_prose,
            prev_state=snap,
        )
        for lbl in eq_l:
            m = _find_matching_item(held_inv, lbl)
            if m is not None:
                ops.append(InventoryOperationSpec(op="equip", holder_id=ch.id, item_id=m.id))
        for lbl in uneq_l:
            m = _find_matching_item(held_eq, lbl)
            if m is not None:
                ops.append(InventoryOperationSpec(op="unequip", holder_id=ch.id, item_id=m.id))
        for lbl in rem_l:
            m = _find_matching_item(all_npc_items, lbl)
            if m is not None and m.id not in consumed_ids and "permanent" not in m.flags:
                ops.append(InventoryOperationSpec(op="drop", holder_id=ch.id, item_id=m.id))
        for lbl in obt_l:
            clean = clean_equipped_display_label(lbl)
            if clean:
                ops.append(InventoryOperationSpec(op="acquire_new", holder_id=ch.id, name=clean))
    return ops


def heuristic_inventory_ops(ctx: ClerkTurnContext) -> list[InventoryOperationSpec]:
    """Deterministic offline InventoryOperationSpec extractor built atop existing transfer & NPC heuristics."""
    custody = collect_custody_state(ctx)
    ops: list[InventoryOperationSpec] = []
    pre_turn = ctx.completed_turn.pre_turn or PreTurnAnalysis()
    for tr in extract_heuristic_item_transfers(
        user_message=ctx.completed_turn.user_message,
        raw_prose=ctx.completed_turn.raw_prose,
        pre_turn=pre_turn,
        present_characters=ctx.scene_characters,
        prev_states_by_char=ctx.prev_states_by_char,
        current_player_state=ctx.current_player_state,
        persona_snapshot=ctx.persona_snapshot if ctx.is_persona_pov() else None,
        dormant_bundled_character_ids=ctx.dormant_bundled_character_ids,
    ):
        if tr.to_holder_id == "location":
            ops.append(
                InventoryOperationSpec(
                    op="drop",
                    holder_id=tr.from_holder_id,
                    item_id=tr.item_id,
                )
            )
        else:
            ops.append(
                InventoryOperationSpec(
                    op="transfer",
                    from_holder_id=tr.from_holder_id,
                    to_holder_id=tr.to_holder_id,
                    item_id=tr.item_id,
                    unwilling=bool(getattr(tr, "unwilling", False)),
                )
            )
    ops.extend(_extract_player_heuristic_ops(ctx, custody))
    ops.extend(_extract_npc_heuristic_ops(ctx, custody))
    return ops


def _build_retry_feedback_prompt(user_prompt: str, issues: InventoryPreviewIssues) -> str:
    notes = [*issues.invalid_reasons, *issues.collision_notes]
    bullet_lines = "\n".join(f"- {n}" for n in notes[:8])
    return (
        f"{user_prompt}\n\n"
        "CORRECTION REQUIRED FROM VALIDATOR:\n"
        f"{bullet_lines}\n"
        "Fix these issues: use exact held item_id or room prop_id for transfers/claims/drops/consumes/equips, "
        "or set distinct=true on acquire_new ONLY if the prose clearly depicts acquiring a genuinely separate new object."
    )


async def _call_inventory_llm(
    ctx: ClerkTurnContext,
    system_prompt: str,
    user_prompt: str,
    dyn_schema: dict[str, Any],
) -> InventoryClerkDelta:
    llm = resolve_clerk_llm_client()
    params = inspect.signature(llm.complete_structured).parameters
    accepts_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {
        "profile": ctx.clerk_prof,
        "temperature": 0.1,
    }
    if "required_properties" in params or accepts_varkw:
        kwargs["required_properties"] = list(InventoryClerkDelta.model_fields.keys())
    if "json_schema" in params or accepts_varkw:
        kwargs["json_schema"] = dyn_schema
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    return await llm.complete_structured(messages, InventoryClerkDelta, **kwargs)


async def resolve_inventory_clerk_step2(ctx: ClerkTurnContext, *, used_live_llm: bool) -> None:
    """Conditionally run Step-2 Inventory Clerk (with at most 1 corrective retry) or offline heuristic."""
    if ctx.is_narrator_turn or ctx.is_static_describe:
        return
    if getattr(ctx.world_delta, "item_transfers", None) or getattr(ctx.world_delta, "claimed_props", None):
        return
    if not bool(getattr(ctx.world_delta, "items_changed", False)) and _has_legacy_char_delta_items(ctx):
        return
    if not used_live_llm:
        ctx.inventory_clerk_ran = True
        ctx.inventory_clerk_ops = heuristic_inventory_ops(ctx)
        return
    if not should_run_inventory_clerk(ctx):
        return
    ctx.inventory_clerk_ran = True

    with telemetry_phase_scope("phase5_clerk", "Inventory Clerk"):
        system_prompt, user_prompt = build_inventory_clerk_prompt(ctx)
        dyn_schema = build_inventory_clerk_json_schema(ctx)
        try:
            delta = await _call_inventory_llm(ctx, system_prompt, user_prompt, dyn_schema)
            issues = preview_inventory_ops_for_retry(ctx, list(delta.operations))
            if issues.needs_retry:
                retry_prompt = _build_retry_feedback_prompt(user_prompt, issues)
                delta = await _call_inventory_llm(ctx, system_prompt, retry_prompt, dyn_schema)
            ctx.inventory_clerk_ops = list(delta.operations)
        except ContentFilterBlockedError:
            raise
        except Exception as exc:
            if not settings.allow_offline_fallback:
                raise
            logger.warning(
                "Step-2 Inventory Clerk failed; falling back to deterministic heuristics (%s)",
                sanitize_log_value(type(exc).__name__),
            )
            ctx.inventory_clerk_ops = heuristic_inventory_ops(ctx)
