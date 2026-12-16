"""Linear reasoning-tag filtering and 3-layer active-branch / unlock_lore visibility gating."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any

from app.engine.bundled_activation import filter_eligible_mention_characters
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.schemas.actor_identity import (
    is_controlled_actor,
    resolve_turn_pov_actor_id,
)
from app.schemas.pov import classify_turn_witness_mode
from app.schemas.party import PartyRecord
from app.schemas.turn import CampaignStateBundle, TurnNodeRecord
from app.schemas.world import (
    LocationContainer,
    LocationNode,
    LoreNode,
    format_distance_meters,
    format_exit_travel_phrase,
    is_edge_revealed,
    resolve_revealed_edge_pairs,
)

logger = logging.getLogger("cybercantina.engine.gm_talk")

_REASONING_TAGS = ("think", "thought", "reasoning", "scratchpad")


def _estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def _collapse_inline(text: str, max_len: int = 120) -> str:
    """Collapse newlines/whitespace into a single bounded preview string."""
    cleaned = " ".join((text or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(1, max_len - 1)].rstrip() + "…"


def strip_reasoning_blocks(text: str) -> str:
    """Linearly strip `<think>`, `<thought>`, `<reasoning>`, and `<scratchpad>` blocks without ReDoS."""
    if not text:
        return ""
    out: list[str] = []
    lower = text.lower()
    idx = 0
    n = len(text)
    while idx < n:
        lt = lower.find("<", idx)
        if lt == -1:
            out.append(text[idx:])
            break
        matched_tag: str | None = None
        tag_end = -1
        for tag in _REASONING_TAGS:
            prefix = f"<{tag}"
            if lower.startswith(prefix, lt):
                after = lt + len(prefix)
                if after < n and lower[after] in (">", " ", "\t", "\n", "\r"):
                    close_gt = lower.find(">", after)
                    if close_gt != -1:
                        matched_tag = tag
                        tag_end = close_gt + 1
                        break
        if matched_tag is None:
            out.append(text[idx : lt + 1])
            idx = lt + 1
            continue
        out.append(text[idx:lt])
        close_token = f"</{matched_tag}>"
        close_pos = lower.find(close_token, tag_end)
        if close_pos == -1:
            # Unclosed wrapper tag: drop remaining reasoning text cleanly.
            break
        idx = close_pos + len(close_token)
    return "".join(out).strip()


class ReasoningTagStreamFilter:
    """Incremental linear filter stripping `<think>`/`<thought>`/`<reasoning>`/`<scratchpad>` during SSE streaming."""

    def __init__(self) -> None:
        self._buf = ""
        self._active_tag: str | None = None

    def feed(self, delta: str) -> str:
        """Consume a streamed chunk and return safe visible text."""
        if not delta:
            return ""
        self._buf += delta
        emitted: list[str] = []

        while self._buf:
            lower = self._buf.lower()
            if self._active_tag is not None:
                close_tok = f"</{self._active_tag}>"
                close_idx = lower.find(close_tok)
                if close_idx != -1:
                    self._buf = self._buf[close_idx + len(close_tok) :]
                    self._active_tag = None
                    continue
                keep = len(close_tok)
                if len(self._buf) > keep:
                    self._buf = self._buf[-keep:]
                break

            lt = lower.find("<")
            if lt == -1:
                emitted.append(self._buf)
                self._buf = ""
                break
            if lt > 0:
                emitted.append(self._buf[:lt])
                self._buf = self._buf[lt:]
                lower = self._buf.lower()

            maybe_prefix = False
            matched_tag: str | None = None
            open_end = -1
            for tag in _REASONING_TAGS:
                open_prefix = f"<{tag}"
                if len(self._buf) < len(open_prefix):
                    if open_prefix.startswith(lower):
                        maybe_prefix = True
                elif lower.startswith(open_prefix):
                    if len(self._buf) == len(open_prefix):
                        maybe_prefix = True
                    elif self._buf[len(open_prefix)] in (">", " ", "\t", "\n", "\r"):
                        gt = self._buf.find(">", len(open_prefix))
                        if gt == -1:
                            maybe_prefix = True
                        else:
                            matched_tag = tag
                            open_end = gt + 1
                            break

            if matched_tag is not None:
                self._active_tag = matched_tag
                self._buf = self._buf[open_end:]
                continue
            if maybe_prefix:
                break
            emitted.append("<")
            self._buf = self._buf[1:]

        return "".join(emitted)

    def flush(self) -> str:
        """Flush remaining non-reasoning tail after stream ends."""
        if self._active_tag is not None:
            self._buf = ""
            return ""
        rest = self._buf
        self._buf = ""
        return rest


@dataclass
class _BranchVisibility:
    bundle: CampaignStateBundle
    valid_turn_ids: set[str]
    unlock_lore: bool
    revealed_lore_ids: set[str]
    revealed_edge_ids: set[str]
    revealed_edge_pairs: set[tuple[str, str]]
    visited_location_ids: set[str]
    visited_container_ids: set[str]
    active_container_ancestors: list[str]
    cont_by_id: dict[str, LocationContainer]
    loc_by_id: dict[str, LocationNode]
    turn_by_id: dict[str, TurnNodeRecord]
    non_secret_reachable_ids: set[str] = field(default_factory=set)
    visible_character_ids: set[str] = field(default_factory=set)
    persona_character_id: str | None = None
    pov_actor_id: str | None = None
    is_persona_pov: bool = True


def _container_ancestors(
    start_container_id: str | None,
    cont_by_id: dict[str, LocationContainer],
) -> list[str]:
    """Return ancestor chain from outermost macro container down to immediate parent."""
    chain: list[str] = []
    seen: set[str] = set()
    curr = start_container_id
    while curr and curr in cont_by_id and curr not in seen:
        seen.add(curr)
        chain.append(curr)
        curr = cont_by_id[curr].parent_container_id
    chain.reverse()
    return chain


def _container_breadcrumb(
    container_id: str | None,
    cont_by_id: dict[str, LocationContainer],
) -> str:
    ancestors = _container_ancestors(container_id, cont_by_id)
    return " › ".join(cont_by_id[cid].name for cid in ancestors if cid in cont_by_id)


def _compute_branch_visibility(bundle: CampaignStateBundle) -> _BranchVisibility:
    snap = bundle.current_world_snapshot
    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    unlock_lore = bool(bundle.campaign.world_settings.unlock_lore)
    persona_snap = getattr(bundle.campaign, "persona_snapshot", None)
    persona_char_id = getattr(bundle.campaign, "persona_character_id", None) or (
        persona_snap.id if persona_snap is not None else None
    )
    leaf_turn = bundle.active_branch_turns[-1] if getattr(bundle, "active_branch_turns", None) else None
    pov_actor_id = resolve_turn_pov_actor_id(
        getattr(bundle.campaign, "active_pov_actor_id", None),
        persona_character_id=persona_char_id,
        fallback_active_pov_actor_id=(
            getattr(leaf_turn, "pov_actor_id", None) if leaf_turn is not None else None
        ),
    )
    cont_by_id = {c.id: c for c in (getattr(bundle, "containers", None) or ())}
    active_ancestors = _container_ancestors(bundle.active_location.container_id, cont_by_id)
    revealed_lore_ids = set(snap.revealed_lore_ids or [])
    revealed_edge_ids = set(snap.revealed_edge_ids or [])
    visited_location_ids = set(snap.visited_location_ids or []) | {bundle.active_location.id}
    visited_container_ids = set(snap.visited_container_ids or []) | set(active_ancestors)
    met_character_ids = list(getattr(snap, "met_character_ids", None) or [])

    revealed_edge_pairs = resolve_revealed_edge_pairs(
        bundle.visible_edges, revealed_edge_ids
    )
    loc_by_id = {loc.id: loc for loc in bundle.visible_locations}
    loc_by_id[bundle.active_location.id] = bundle.active_location
    turn_by_id = {t.id: t for t in bundle.active_branch_turns}
    start_loc_id = next(
        (loc.id for loc in bundle.visible_locations if loc.is_starting_location),
        bundle.visible_locations[0].id if bundle.visible_locations else bundle.active_location.id,
    )
    non_secret_reachable_ids = compute_non_secret_reachable_location_ids(
        bundle.visible_locations,
        bundle.visible_edges,
        start_location_id=start_loc_id,
        revealed_edge_ids=revealed_edge_ids,
        revealed_edge_pairs=revealed_edge_pairs,
        visited_location_ids=visited_location_ids,
        current_location_id=bundle.active_location.id,
    )
    is_persona_pov = not pov_actor_id or (
        persona_char_id is not None and pov_actor_id == persona_char_id
    )
    eff_ctrl_persona_id = persona_char_id if is_persona_pov else None
    char_records_map = getattr(bundle, "character_records", None) or {}
    ai_cast = [
        c
        for c in char_records_map.values()
        if not (is_persona_pov and c.character_scope == "campaign_persona")
        and not is_controlled_actor(c.id, eff_ctrl_persona_id, pov_actor_id)
    ]
    visible_chars = filter_eligible_mention_characters(
        ai_cast,
        present_character_ids=set(getattr(bundle, "present_character_ids", None) or ()),
        met_character_ids=met_character_ids,
        parties=getattr(snap, "parties", None) or [],
        character_states=getattr(bundle, "character_states", None) or {},
        unlock_lore=unlock_lore,
    )
    visible_character_ids = {c.id for c in visible_chars}
    return _BranchVisibility(
        bundle=bundle,
        valid_turn_ids=valid_turn_ids,
        unlock_lore=unlock_lore,
        revealed_lore_ids=revealed_lore_ids,
        revealed_edge_ids=revealed_edge_ids,
        revealed_edge_pairs=revealed_edge_pairs,
        visited_location_ids=visited_location_ids,
        visited_container_ids=visited_container_ids,
        active_container_ancestors=active_ancestors,
        cont_by_id=cont_by_id,
        loc_by_id=loc_by_id,
        turn_by_id=turn_by_id,
        non_secret_reachable_ids=non_secret_reachable_ids,
        visible_character_ids=visible_character_ids,
        persona_character_id=persona_char_id,
        pov_actor_id=pov_actor_id,
        is_persona_pov=is_persona_pov,
    )


def is_turn_visible_to_gm(turn: TurnNodeRecord, vis: _BranchVisibility) -> bool:
    """Return True if `turn` is visible under GM Mode or was witnessed by `vis.pov_actor_id`."""
    if vis.unlock_lore or not vis.pov_actor_id:
        return True
    return (
        classify_turn_witness_mode(
            turn,
            vis.pov_actor_id,
            persona_character_id=vis.persona_character_id,
        )
        != "unwitnessed"
    )


def strip_unreceived_whispers_from_user_message(
    user_message: str,
    turn: TurnNodeRecord,
    vis: _BranchVisibility,
) -> str:
    """In Player Mode, strip directed whispers targeting other characters on witnessed non-native turns."""
    if vis.unlock_lore or not vis.pov_actor_id or not user_message:
        return user_message
    mode = classify_turn_witness_mode(
        turn,
        vis.pov_actor_id,
        persona_character_id=vis.persona_character_id,
    )
    if mode == "native":
        return user_message
    other_whispers = [
        w
        for w in (getattr(turn, "whispers", None) or ())
        if getattr(w, "character_id", None) != vis.pov_actor_id
    ]
    if not other_whispers:
        return user_message
    drop_raw = {
        line.strip()
        for w in other_whispers
        for line in (getattr(w, "raw_lines", None) or ())
        if line and line.strip()
    }
    other_mentions = {
        f"@{w.character_name.strip().casefold()}"
        for w in other_whispers
        if getattr(w, "character_name", None) and w.character_name.strip()
    }
    kept_lines: list[str] = []
    for raw_line in user_message.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            kept_lines.append(raw_line)
            continue
        if stripped in drop_raw:
            continue
        low_line = stripped.casefold()
        if any(
            low_line == m
            or low_line.startswith(m + " ")
            or low_line.startswith(m + ":")
            or low_line.startswith(m + ",")
            for m in other_mentions
        ):
            continue
        cleaned_line = raw_line
        for rl in sorted(drop_raw, key=len, reverse=True):
            if len(rl) >= 4 and rl in cleaned_line:
                cleaned_line = cleaned_line.replace(rl, "").strip()
        if cleaned_line:
            kept_lines.append(cleaned_line)
    cleaned = "\n".join(kept_lines).strip()
    return cleaned if cleaned else "[Scene exchange]"


def is_party_visible_to_gm(party: PartyRecord, vis: _BranchVisibility) -> bool:
    """Return True if at least one NPC member in `party` is visible under `vis`."""
    if vis.unlock_lore:
        return True
    eff_ctrl_persona = vis.persona_character_id if vis.is_persona_pov else None
    return any(
        not is_controlled_actor(mid, eff_ctrl_persona, vis.pov_actor_id)
        and mid in vis.visible_character_ids
        for mid in party.member_ids
    )


def visible_party_member_ids(party: PartyRecord, vis: _BranchVisibility) -> list[str]:
    """Return party member IDs visible under `vis`."""
    if vis.unlock_lore:
        return list(party.member_ids)
    eff_ctrl_persona = vis.persona_character_id if vis.is_persona_pov else None
    return [
        mid
        for mid in party.member_ids
        if is_controlled_actor(mid, eff_ctrl_persona, vis.pov_actor_id)
        or mid in vis.visible_character_ids
    ]


def _visible_location_exits_for_gm(
    loc_id: str,
    vis: _BranchVisibility,
) -> list[dict[str, Any]]:
    """Return spoiler-gated outgoing connections from `loc_id` for GM Talk and GM Tools."""
    if not vis.unlock_lore and loc_id not in vis.visited_location_ids:
        return []
    exits: list[dict[str, Any]] = []
    for edge in vis.bundle.visible_edges:
        if edge.from_location_id != loc_id:
            continue
        revealed = is_edge_revealed(
            edge.id,
            edge.from_location_id,
            edge.to_location_id,
            vis.revealed_edge_ids,
            vis.revealed_edge_pairs,
        )
        if edge.is_secret and not revealed and not vis.unlock_lore:
            continue
        dest = vis.loc_by_id.get(edge.to_location_id)
        dest_name = dest.name if dest else edge.to_location_id
        entry: dict[str, Any] = {
            "edge_id": edge.id,
            "destination": dest_name,
            "direction_label": edge.direction_label,
            "compass_direction": edge.compass_direction,
            "distance": format_distance_meters(edge.distance_meters),
            "travel": format_exit_travel_phrase(
                edge.distance_meters, edge.speed_modifier, edge.travel_mode
            ),
            "speed_modifier": edge.speed_modifier,
            "travel_mode": edge.travel_mode,
            "obstacles": list(edge.obstacles),
            "is_blocked": bool(edge.is_blocked),
        }
        if edge.is_secret:
            entry["secret_status"] = (
                "Secret · Discovered" if revealed else "Secret · Hidden"
            )
        exits.append(entry)
    return exits


def _is_lore_visible(
    lore: LoreNode,
    vis: _BranchVisibility,
    *,
    owner_location_id: str | None = None,
    owner_container_id: str | None = None,
) -> bool:
    """Enforce `unlock_lore` gating across world, location, and L1 container lore."""
    if vis.unlock_lore:
        return True
    if lore.category == "secret" and lore.id not in vis.revealed_lore_ids:
        return False
    if owner_location_id and owner_location_id not in vis.visited_location_ids:
        return False
    if owner_container_id and owner_container_id not in vis.visited_container_ids:
        return False
    return True


def _collect_permitted_lore(
    vis: _BranchVisibility,
) -> list[tuple[LoreNode, str, str | None, str | None]]:
    """Return (LoreNode, scope_label, owner_location_id, owner_container_id) visible under unlock_lore."""
    out: list[tuple[LoreNode, str, str | None, str | None]] = []
    seen_ids: set[str] = set()

    for lore in vis.bundle.world_lore_nodes:
        if lore.id not in seen_ids and _is_lore_visible(lore, vis):
            seen_ids.add(lore.id)
            out.append((lore, "World Codex", None, None))

    for loc in vis.loc_by_id.values():
        for lore in loc.lore_nodes:
            if lore.id not in seen_ids and _is_lore_visible(lore, vis, owner_location_id=loc.id):
                seen_ids.add(lore.id)
                out.append((lore, loc.name, loc.id, None))

    for cont in vis.cont_by_id.values():
        for lore in cont.lore_nodes:
            if lore.id not in seen_ids and _is_lore_visible(lore, vis, owner_container_id=cont.id):
                seen_ids.add(lore.id)
                out.append((lore, cont.name, None, cont.id))

    return out


def _lore_badge(lore: LoreNode, scope_label: str, vis: _BranchVisibility) -> str:
    if lore.category == "secret":
        if lore.id in vis.revealed_lore_ids:
            return "Secret · Discovered"
        return "Secret · Hidden"
    return f"{scope_label} · {lore.category.title()}"
