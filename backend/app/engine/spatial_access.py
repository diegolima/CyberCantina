"""Pure effective spatial-access resolver and boundary edge projection helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.schemas.character import CharacterStateSnapshot, ItemInstance
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.party import PartyRecord
from app.schemas.persona import PersonaItemInstance, PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.spatial_links import (
    DoorDecision,
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
    directed_edge_key,
)
from app.schemas.world import LocationEdge, NeighborLocationView

EdgeAccessStatus = Literal[
    "open",
    "branch_unlocked",
    "accessible_item",
    "accessible_clearance",
    "accessible_escort",
    "blocked",
]


@dataclass(frozen=True)
class EdgeAccessResolution:
    """Resolved traversability and human-readable access provenance for a directed edge."""

    status: EdgeAccessStatus
    effective_blocked: bool
    traversable: bool
    via_item_name: str | None = None
    grant_source: str | None = None


def override_matches_edge(
    from_location_id: str,
    to_location_id: str,
    overrides: Sequence[MovementLinkOverride],
) -> bool:
    """Return True if any link override matches the directed `(from_location_id, to_location_id)` edge."""
    for ov in overrides:
        if ov.from_location_id == from_location_id and ov.to_location_id == to_location_id:
            return True
        if (
            ov.bidirectional
            and ov.from_location_id == to_location_id
            and ov.to_location_id == from_location_id
        ):
            return True
    return False


def resolve_effective_edge_blocked(
    from_location_id: str,
    to_location_id: str,
    base_is_blocked: bool,
    edge_block_overrides: Mapping[str, bool] | None = None,
) -> bool:
    """Return effective branch-scoped blocked state for a directed edge."""
    if edge_block_overrides:
        key = directed_edge_key(from_location_id, to_location_id)
        if key in edge_block_overrides:
            return bool(edge_block_overrides[key])
    return bool(base_is_blocked)


def collect_item_unlock_overrides(
    items: Sequence[ItemInstance | PersonaItemInstance],
) -> list[MovementLinkOverride]:
    """Collect deduplicated `unlocks_links` overrides across equipped/inventory items."""
    raw: list[MovementLinkOverride] = []
    for item in items:
        links = getattr(item, "unlocks_links", None)
        if links:
            raw.extend(links)
    return _dedupe_schema_link_overrides(raw) if raw else []


def find_matching_unlock_item_name(
    from_location_id: str,
    to_location_id: str,
    items: Sequence[ItemInstance | PersonaItemInstance],
) -> str | None:
    """Return the first item name whose `unlocks_links` covers the directed edge."""
    for item in items:
        links = getattr(item, "unlocks_links", None)
        if links and override_matches_edge(from_location_id, to_location_id, links):
            return item.name
    return None


def resolve_actor_edge_access(
    from_location_id: str,
    to_location_id: str,
    *,
    base_is_blocked: bool,
    edge_block_overrides: Mapping[str, bool] | None = None,
    actor_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    actor_bypass_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> EdgeAccessResolution:
    """Resolve an actor's effective access across a directed edge."""
    eff_blocked = resolve_effective_edge_blocked(
        from_location_id,
        to_location_id,
        base_is_blocked,
        edge_block_overrides,
    )
    if not eff_blocked:
        if base_is_blocked:
            return EdgeAccessResolution(
                status="branch_unlocked",
                effective_blocked=False,
                traversable=True,
                grant_source="branch",
            )
        return EdgeAccessResolution(
            status="open",
            effective_blocked=False,
            traversable=True,
        )

    matched_item = find_matching_unlock_item_name(from_location_id, to_location_id, actor_items)
    if matched_item is not None:
        return EdgeAccessResolution(
            status="accessible_item",
            effective_blocked=True,
            traversable=True,
            via_item_name=matched_item,
            grant_source="item",
        )

    if override_matches_edge(from_location_id, to_location_id, actor_bypass_links):
        return EdgeAccessResolution(
            status="accessible_clearance",
            effective_blocked=True,
            traversable=True,
            grant_source="clearance",
        )

    escort_item = find_matching_unlock_item_name(from_location_id, to_location_id, escort_items)
    if escort_item is not None or override_matches_edge(
        from_location_id, to_location_id, escort_bypass_links
    ):
        return EdgeAccessResolution(
            status="accessible_escort",
            effective_blocked=True,
            traversable=True,
            via_item_name=escort_item,
            grant_source="escort",
        )

    return EdgeAccessResolution(
        status="blocked",
        effective_blocked=True,
        traversable=False,
    )


def format_exit_access_tag(resolution: EdgeAccessResolution) -> str | None:
    """Format a compact access tag for prompts, or None when an edge is normally open."""
    if resolution.status == "open":
        return None
    if resolution.status == "branch_unlocked":
        return "UNLOCKED"
    if resolution.status == "accessible_item":
        if resolution.via_item_name:
            return f"ACCESSIBLE (via {resolution.via_item_name})"
        return "ACCESSIBLE (key)"
    if resolution.status == "accessible_clearance":
        return "ACCESSIBLE (clearance)"
    if resolution.status == "accessible_escort":
        if resolution.via_item_name:
            return f"ACCESSIBLE (escort; via {resolution.via_item_name})"
        return "ACCESSIBLE (escort)"
    return "BLOCKED"


def apply_edge_block_overrides(
    edges: Sequence[LocationEdge],
    edge_block_overrides: Mapping[str, bool] | None = None,
) -> list[LocationEdge]:
    """Return edge copies with branch-scoped `edge_block_overrides` applied."""
    if not edge_block_overrides:
        return list(edges)
    out: list[LocationEdge] = []
    for edge in edges:
        eff = resolve_effective_edge_blocked(
            edge.from_location_id,
            edge.to_location_id,
            edge.is_blocked,
            edge_block_overrides,
        )
        if eff != bool(edge.is_blocked):
            out.append(edge.model_copy(update={"is_blocked": eff}))
        else:
            out.append(edge)
    return out


def resolve_unit_traversable_edges(
    edges: Sequence[LocationEdge],
    *,
    edge_block_overrides: Mapping[str, bool] | None = None,
    member_states: Sequence[CharacterStateSnapshot] = (),
) -> list[LocationEdge]:
    """Project branch lock overrides plus active unit members' held `unlocks_links` onto edges."""
    member_items: list[ItemInstance] = []
    for st in member_states:
        member_items.extend(st.equipped or ())
        member_items.extend(st.inventory or ())
    item_overrides = collect_item_unlock_overrides(member_items)
    if not edge_block_overrides and not item_overrides:
        return list(edges)

    out: list[LocationEdge] = []
    for edge in edges:
        eff = resolve_effective_edge_blocked(
            edge.from_location_id,
            edge.to_location_id,
            edge.is_blocked,
            edge_block_overrides,
        )
        if eff and item_overrides and override_matches_edge(
            edge.from_location_id, edge.to_location_id, item_overrides
        ):
            eff = False
        if eff != bool(edge.is_blocked):
            out.append(edge.model_copy(update={"is_blocked": eff}))
        else:
            out.append(edge)
    return out


def collect_player_party_escort_access(
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    *,
    active_location_id: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[ItemInstance], list[MovementLinkOverride]]:
    """Collect held items and standing clearances strictly from co-located active player-party companions."""
    if not parties or not character_states or not active_location_id:
        return [], []
    companion_ids: list[str] = []
    seen_cids: set[str] = set()
    for p in parties:
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            continue
        if p.movement_plan is not None and p.movement_plan.in_transit:
            continue
        for mid in p.member_ids:
            if (
                not is_controlled_actor(
                    mid,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
                and mid not in seen_cids
            ):
                seen_cids.add(mid)
                companion_ids.append(mid)

    escort_items: list[ItemInstance] = []
    escort_bypass: list[MovementLinkOverride] = []
    for cid in companion_ids:
        st = character_states.get(cid)
        if st is None:
            continue
        if st.current_location_id != active_location_id:
            continue
        if st.movement_plan is not None and st.movement_plan.in_transit:
            continue
        escort_items.extend(st.equipped or ())
        escort_items.extend(st.inventory or ())
        if st.movement_plan is not None and st.movement_plan.bypass_blocked_links:
            escort_bypass.extend(st.movement_plan.bypass_blocked_links)
    return escort_items, _dedupe_schema_link_overrides(escort_bypass)


def resolve_player_access_inputs(
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    *,
    active_location_id: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[
    list[ItemInstance | PersonaItemInstance],
    list[MovementLinkOverride],
    list[ItemInstance],
    list[MovementLinkOverride],
]:
    """Resolve player items, standing clearances, and active-party escort access for prompt/clerk formatting."""
    eff_actor_id = (player_actor_id or "").strip() or (persona_character_id or "").strip()
    pov_state = character_states.get(eff_actor_id) if (character_states and eff_actor_id) else None
    if pov_state is not None and (pov_state.equipped or pov_state.inventory or pov_state.bypass_blocked_links):
        player_items: list[ItemInstance | PersonaItemInstance] = [
            *pov_state.equipped,
            *pov_state.inventory,
        ]
        player_bypass = list(pov_state.bypass_blocked_links)
    elif current_player_state is not None:
        player_items = [
            *current_player_state.equipped,
            *current_player_state.inventory,
        ]
        player_bypass = list(current_player_state.player_bypass_blocked_links)
    elif persona_snapshot is not None:
        player_items = [*persona_snapshot.equipped, *persona_snapshot.inventory]
        player_bypass = []
    else:
        player_items = []
        player_bypass = []
    escort_items, escort_bypass = collect_player_party_escort_access(
        parties,
        character_states,
        active_location_id=active_location_id,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    return player_items, player_bypass, escort_items, escort_bypass


def format_phase1_neighbor_summary(
    neighbors: Sequence[NeighborLocationView],
    *,
    active_location_id: str,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> str:
    """Render concise Phase 1 Adjacent Exits list with resolved access tags."""
    if not neighbors:
        return "None"
    parts: list[str] = []
    for n in neighbors:
        resolution = resolve_actor_edge_access(
            active_location_id,
            n.destination.id,
            base_is_blocked=n.is_blocked,
            edge_block_overrides=edge_block_overrides,
            actor_items=player_items,
            actor_bypass_links=player_bypass_blocked_links,
            escort_items=escort_items,
            escort_bypass_links=escort_bypass_links,
        )
        tag = format_exit_access_tag(resolution)
        tag_suffix = f"; {tag}" if tag else ""
        parts.append(f"{n.destination.name} (via {n.direction_label}{tag_suffix})")
    return ", ".join(parts)


@dataclass(slots=True)
class MultiOccupantDoorOutcome:
    """Resolved door-state outcome across one or more adjacent threshold occupants."""

    resolved_decisions: dict[str, DoorDecision] = field(default_factory=dict)
    winning_open_mode: Literal["unlock_door", "admit_once"] | None = None
    opener_character_ids: list[str] = field(default_factory=list)
    step_out_character_ids: list[str] = field(default_factory=list)
    all_silent: bool = False
    silent_character_ids: list[str] = field(default_factory=list)


def clamp_door_decision_for_capability(
    decision: DoorDecision | None,
    can_open: bool,
) -> DoorDecision:
    """Clamp opening/stepping decisions when the NPC lacks reverse-edge access."""
    if decision is None:
        return "talk_through_door"
    if not can_open and decision in ("admit_once", "unlock_door", "step_out"):
        return "talk_through_door"
    return decision


def resolve_multi_occupant_door_outcome(
    cognitions: Mapping[str, object],
    capability_by_id: Mapping[str, bool],
    participant_order: Sequence[str] | None = None,
) -> MultiOccupantDoorOutcome:
    """Arbitrate multi-occupant door decisions (`unlock_door` > `admit_once`, independent `step_out`)."""
    order = list(participant_order) if participant_order is not None else list(cognitions.keys())
    resolved: dict[str, DoorDecision] = {}
    unlockers: list[str] = []
    admitters: list[str] = []
    step_outs: list[str] = []
    silents: list[str] = []

    for cid in order:
        cog = cognitions.get(cid)
        if cog is None or getattr(cog, "skipped", False):
            continue
        raw_dec: DoorDecision | None = getattr(cog, "door_decision", None)
        eff = clamp_door_decision_for_capability(raw_dec, capability_by_id.get(cid, True))
        resolved[cid] = eff
        if eff == "unlock_door":
            unlockers.append(cid)
        elif eff == "admit_once":
            admitters.append(cid)
        elif eff == "step_out":
            step_outs.append(cid)
        elif eff == "ignore_silent":
            silents.append(cid)

    winning_mode: Literal["unlock_door", "admit_once"] | None = None
    openers: list[str] = []
    if unlockers:
        winning_mode = "unlock_door"
        openers = unlockers
    elif admitters:
        winning_mode = "admit_once"
        openers = admitters

    return MultiOccupantDoorOutcome(
        resolved_decisions=resolved,
        winning_open_mode=winning_mode,
        opener_character_ids=openers,
        step_out_character_ids=step_outs,
        all_silent=bool(resolved) and len(silents) == len(resolved),
        silent_character_ids=silents,
    )
