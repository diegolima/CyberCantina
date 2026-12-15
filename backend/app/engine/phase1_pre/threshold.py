"""Phase 1 & pre-Phase-1 helpers for bidirectional threshold interactions and /knock."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.engine.mentions import DecomposedUserMessage
from app.engine.spatial_access import resolve_actor_edge_access
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, ItemInstance
from app.schemas.party import MovementLinkOverride, PartyRecord
from app.schemas.persona import PersonaItemInstance
from app.schemas.world import LocationEdge, NeighborLocationView

_KNOCK_CMD_RE = re.compile(r"^\s*/knock(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
_THRESHOLD_VERB_RE = re.compile(
    r"\b(knock\w*|rap\w*|bang\w*|pound\w*|tap\w*|rattle\w*|try the door|try the handle|"
    r"call through|yell through|shout through|buzz(?:es|ed|ing)?|intercom|ring(?:s|ing)?|"
    r"speak through the door|ask through the door)\b",
    re.IGNORECASE,
)
MAX_THRESHOLD_TARGETS_PER_TURN = 3


@dataclass(slots=True)
class ThresholdResolutionResult:
    """Resolved adjacent blocked-door target and occupants for Phase 2–5."""

    target_location_id: str | None = None
    contact_mode: str = "none"
    threshold_characters: list[CharacterRecord] | None = None
    empty_room: bool = False


def get_blocked_visible_neighbors(
    neighbors: Sequence[NeighborLocationView],
    *,
    active_location_id: str,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> list[NeighborLocationView]:
    """Return visible adjacent exits that are currently blocked to the player."""
    blocked: list[NeighborLocationView] = []
    seen_dest: set[str] = set()
    for nb in neighbors:
        dest_id = nb.destination.id
        if dest_id in seen_dest:
            continue
        res = resolve_actor_edge_access(
            active_location_id,
            dest_id,
            base_is_blocked=nb.is_blocked,
            edge_block_overrides=edge_block_overrides,
            actor_items=player_items,
            actor_bypass_links=player_bypass_blocked_links,
            escort_items=escort_items,
            escort_bypass_links=escort_bypass_links,
        )
        if not res.traversable:
            seen_dest.add(dest_id)
            blocked.append(nb)
    return blocked


def parse_knock_slash_command(
    raw_message: str,
    blocked_neighbors: Sequence[NeighborLocationView],
    *,
    explicit_target_location_id: str | None = None,
) -> tuple[bool, str | None, str | None, str | None]:
    """Parse `/knock [destination] [:| message]`.

    Returns ``(is_knock, resolved_dest_id, remainder_message, error_detail)``.
    """
    m = _KNOCK_CMD_RE.match(raw_message or "")
    if not m:
        return False, None, None, None

    arg_text = (m.group(1) or "").strip()
    by_id = {nb.destination.id: nb for nb in blocked_neighbors}

    if explicit_target_location_id:
        clean_id = explicit_target_location_id.strip()
        if clean_id not in by_id:
            return (
                True,
                None,
                None,
                "Selected door/exit is not a currently blocked adjacent exit.",
            )
        rem = arg_text.lstrip(":|- ").strip() or None
        return True, clean_id, rem, None

    if not blocked_neighbors:
        return (
            True,
            None,
            None,
            "There are no locked or blocked adjacent doors/exits here to knock on.",
        )

    if not arg_text:
        if len(blocked_neighbors) == 1:
            return True, blocked_neighbors[0].destination.id, None, None
        names = ", ".join(nb.destination.name for nb in blocked_neighbors)
        return (
            True,
            None,
            None,
            f"Multiple locked exits nearby ({names}); specify which door to /knock on.",
        )

    if arg_text.startswith('"'):
        end_q = arg_text.find('"', 1)
        if end_q > 1:
            quoted = arg_text[1:end_q].strip()
            rest = arg_text[end_q + 1 :].lstrip(":|- ").strip() or None
            matched = _match_blocked_neighbor_name(quoted, blocked_neighbors)
            if matched is not None:
                return True, matched.destination.id, rest, None

    sorted_nbs = sorted(blocked_neighbors, key=lambda n: len(n.destination.name), reverse=True)
    lower_arg = arg_text.lower()
    for nb in sorted_nbs:
        cand_name = nb.destination.name.strip()
        cand_id = nb.destination.id.strip()
        for token in (cand_name, cand_id):
            if token and lower_arg.startswith(token.lower()):
                tail = arg_text[len(token) :]
                if not tail or tail[0] in (" ", ":", "|", "-", "\n"):
                    rem = tail.lstrip(":|- ").strip() or None
                    return True, nb.destination.id, rem, None

    if len(blocked_neighbors) == 1:
        return True, blocked_neighbors[0].destination.id, arg_text, None

    names = ", ".join(nb.destination.name for nb in blocked_neighbors)
    return (
        True,
        None,
        None,
        f"Could not match '/knock' destination. Blocked exits here: {names}.",
    )


def _match_blocked_neighbor_name(
    raw_query: str,
    blocked_neighbors: Sequence[NeighborLocationView],
) -> NeighborLocationView | None:
    q = re.sub(r"\s+", " ", (raw_query or "").strip().lower())
    if not q:
        return None
    for nb in blocked_neighbors:
        if nb.destination.id.strip().lower() == q or nb.destination.name.strip().lower() == q:
            return nb
    return None


def _get_effective_character_location(
    char_id: str,
    *,
    character_states: Mapping[str, CharacterStateSnapshot],
    parties: Sequence[PartyRecord],
) -> str | None:
    for p in parties:
        if char_id in p.member_ids and p.location_id:
            return p.location_id
    st = character_states.get(char_id)
    if st is not None and st.current_location_id:
        return st.current_location_id
    return None


def _is_unit_waiting_at_threshold_for_active(
    char_id: str,
    *,
    active_location_id: str,
    character_states: Mapping[str, CharacterStateSnapshot],
    parties: Sequence[PartyRecord],
) -> bool:
    if not active_location_id:
        return False
    for p in parties:
        if char_id in p.member_ids and p.movement_plan is not None:
            if (
                p.movement_plan.status == "waiting_at_threshold"
                and p.movement_plan.blocked_target_location_id == active_location_id
            ):
                return True
    st = character_states.get(char_id)
    if st is not None and st.movement_plan is not None:
        return (
            st.movement_plan.status == "waiting_at_threshold"
            and st.movement_plan.blocked_target_location_id == active_location_id
        )
    return False


def collect_adjacent_threshold_character_ids(
    *,
    participants: Sequence[CharacterRecord],
    present_character_ids: set[str],
    blocked_neighbors: Sequence[NeighborLocationView],
    character_states: Mapping[str, CharacterStateSnapshot],
    parties: Sequence[PartyRecord],
    active_location_id: str = "",
    all_visible_neighbors: Sequence[NeighborLocationView] = (),
) -> dict[str, str]:
    """Map character_id -> adjacent threshold location for blocked-room occupants & threshold visitors."""
    blocked_dest_ids = {nb.destination.id for nb in blocked_neighbors}
    visible_dest_ids = {nb.destination.id for nb in all_visible_neighbors} | blocked_dest_ids
    if not blocked_dest_ids and not active_location_id:
        return {}
    mapping: dict[str, str] = {}
    for ch in participants:
        if ch.id in present_character_ids:
            continue
        loc_id = _get_effective_character_location(
            ch.id,
            character_states=character_states,
            parties=parties,
        )
        if not loc_id:
            continue
        if loc_id in blocked_dest_ids or (
            active_location_id
            and (not visible_dest_ids or loc_id in visible_dest_ids)
            and _is_unit_waiting_at_threshold_for_active(
                ch.id,
                active_location_id=active_location_id,
                character_states=character_states,
                parties=parties,
            )
        ):
            mapping[ch.id] = loc_id
    return mapping


def format_phase1_threshold_candidates(
    neighbors: Sequence[NeighborLocationView],
    *,
    active_location_id: str,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> str:
    """Format blocked visible exits for Phase 1 `threshold_target_location_id` detection."""
    blocked = get_blocked_visible_neighbors(
        neighbors,
        active_location_id=active_location_id,
        edge_block_overrides=edge_block_overrides,
        player_items=player_items,
        player_bypass_blocked_links=player_bypass_blocked_links,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass_links,
    )
    if not blocked:
        return ""
    lines = [
        f"- id='{nb.destination.id}': {nb.destination.name} "
        f"({', '.join(nb.obstacles) if nb.obstacles else 'Locked / Blocked'})"
        for nb in blocked
    ]
    return (
        "\nBlocked Adjacent Threshold Exits (set threshold_target_location_id to exact exit id ONLY "
        "if the player is knocking, rattling, calling through, or directly addressing someone inside that locked exit):\n"
        + "\n".join(lines)
    )


def detect_threshold_target_heuristic(
    user_message: str,
    neighbors: Sequence[NeighborLocationView],
    *,
    active_location_id: str = "",
    edge_block_overrides: Mapping[str, bool] | None = None,
) -> str | None:
    """Offline/fallback detector for threshold knocking or door-calling against blocked exits."""
    if not user_message or not neighbors:
        return None
    blocked = get_blocked_visible_neighbors(
        neighbors,
        active_location_id=active_location_id,
        edge_block_overrides=edge_block_overrides,
    )
    if not blocked:
        return None
    msg_lower = user_message.lower()
    if not _THRESHOLD_VERB_RE.search(msg_lower):
        return None
    for nb in blocked:
        if nb.destination.name.lower() in msg_lower or nb.destination.id.lower() in msg_lower:
            return nb.destination.id
        words = [w.lower() for w in nb.destination.name.split() if len(w) > 3]
        if any(re.search(rf"\b{re.escape(w)}\b", msg_lower) for w in words):
            return nb.destination.id
    if len(blocked) == 1:
        return blocked[0].destination.id
    return None


def resolve_phase1_threshold_targets(
    *,
    explicit_target_location_id: str | None,
    phase1_target_location_id: str | None,
    blocked_neighbors: Sequence[NeighborLocationView],
    participants: Sequence[CharacterRecord],
    present_character_ids: set[str],
    character_states: Mapping[str, CharacterStateSnapshot],
    parties: Sequence[PartyRecord],
    decomposed_message: DecomposedUserMessage | None,
    world_edges: Sequence[LocationEdge],
    user_message: str,
    active_location_id: str = "",
    all_visible_neighbors: Sequence[NeighborLocationView] = (),
) -> ThresholdResolutionResult:
    """Resolve validated adjacent threshold destination + occupant/visitor NPCs (capped at 3)."""
    del world_edges  # neighbors are already visibility-filtered non-secret/revealed exits
    by_id = {nb.destination.id: nb for nb in blocked_neighbors}

    resolved_dest_id: str | None = None
    contact_mode = "none"
    if explicit_target_location_id and explicit_target_location_id in by_id:
        resolved_dest_id = explicit_target_location_id
        contact_mode = "knock"
    elif phase1_target_location_id:
        raw_p1 = phase1_target_location_id.strip()
        if raw_p1 in by_id:
            resolved_dest_id = raw_p1
        else:
            matched_nb = _match_blocked_neighbor_name(raw_p1, blocked_neighbors)
            if matched_nb is not None:
                resolved_dest_id = matched_nb.destination.id
        if resolved_dest_id:
            contact_mode = "knock"

    adj_map = collect_adjacent_threshold_character_ids(
        participants=participants,
        present_character_ids=present_character_ids,
        blocked_neighbors=blocked_neighbors,
        character_states=character_states,
        parties=parties,
        active_location_id=active_location_id,
        all_visible_neighbors=all_visible_neighbors,
    )

    mentioned_adj_ids: list[str] = []
    if decomposed_message and decomposed_message.whispers:
        for w in decomposed_message.whispers:
            if w.character_id in adj_map and w.character_id not in mentioned_adj_ids:
                mentioned_adj_ids.append(w.character_id)

    waiting_mentioned = [
        cid
        for cid in mentioned_adj_ids
        if _is_unit_waiting_at_threshold_for_active(
            cid,
            active_location_id=active_location_id,
            character_states=character_states,
            parties=parties,
        )
    ]

    if resolved_dest_id is None and mentioned_adj_ids:
        resolved_dest_id = adj_map[mentioned_adj_ids[0]]
        contact_mode = (
            "waiting_visitor_reply"
            if mentioned_adj_ids[0] in waiting_mentioned
            else "mention"
        )

    if resolved_dest_id is None:
        return ThresholdResolutionResult(
            target_location_id=None,
            contact_mode="none",
            threshold_characters=[],
            empty_room=False,
        )

    # Prioritize @mentioned targets in the resolved room/staging threshold up to MAX_THRESHOLD_TARGETS_PER_TURN.
    matching_pool = [
        ch
        for ch in participants
        if adj_map.get(ch.id) == resolved_dest_id and ch.id not in present_character_ids
    ]
    mentioned_set = set(mentioned_adj_ids)
    prioritized = [ch for ch in matching_pool if ch.id in mentioned_set]
    others = [ch for ch in matching_pool if ch.id not in mentioned_set]
    occupants = [*prioritized, *others][:MAX_THRESHOLD_TARGETS_PER_TURN]
    eff_mode = contact_mode if contact_mode != "none" else "knock"
    return ThresholdResolutionResult(
        target_location_id=resolved_dest_id,
        contact_mode=eff_mode,
        threshold_characters=occupants,
        empty_room=(len(occupants) == 0),
    )
