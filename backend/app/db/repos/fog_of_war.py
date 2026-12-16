"""Deterministic fog-of-war discovery seeding, merging, and legacy fallback helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set as AbstractSet
import json
import sqlite3
from typing import Any, Literal

from app.engine.spatial_access import (
    collect_item_unlock_overrides,
    override_matches_edge,
)
from app.schemas.actor_identity import (
    is_legacy_player_sentinel,
    merge_actor_disclosure_maps,
    resolve_legacy_actor_id,
)
from app.schemas.character import (
    CharacterDiscoveredState,
    CharacterStateSnapshot,
    ItemInstance,
)
from app.schemas.party import (
    CharacterDefaultRoutineSpec,
    MovementPlan,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
)
from app.schemas.spatial_links import (
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
)
from app.schemas.turn import CampaignRecord, TurnNodeRecord, WorldStateSnapshot
from app.schemas.world import LocationContainer, LocationNode, WorldRecord


def _dedupe_ids(values: Sequence[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        clean = str(raw or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def collect_ancestor_container_ids(
    location_id: str,
    locations_by_id: Mapping[str, LocationNode],
    containers_by_id: Mapping[str, LocationContainer],
) -> list[str]:
    """Return ordered container ancestor IDs (innermost -> outermost) for a location."""
    loc = locations_by_id.get(location_id)
    if loc is None or not loc.container_id:
        return []
    ancestors: list[str] = []
    seen: set[str] = set()
    cur_id: str | None = loc.container_id
    while cur_id and cur_id not in seen:
        seen.add(cur_id)
        ancestors.append(cur_id)
        container = containers_by_id.get(cur_id)
        cur_id = container.parent_container_id if container is not None else None
    return ancestors


def _find_depth1_container_id(
    location_id: str,
    locations_by_id: Mapping[str, LocationNode],
    containers_by_id: Mapping[str, LocationContainer],
) -> str | None:
    for cid in collect_ancestor_container_ids(location_id, locations_by_id, containers_by_id):
        container = containers_by_id.get(cid)
        if container is not None and container.depth == 1:
            return cid
    return None


def _collect_plan_stop_location_ids(
    movement_plan: MovementPlan | None,
    default_routine: CharacterDefaultRoutineSpec | None,
    valid_location_ids: AbstractSet[str],
) -> list[str]:
    candidates: list[str] = []
    if movement_plan is not None:
        candidates.extend(stop.location_id for stop in movement_plan.route_stops)
        candidates.extend(movement_plan.target_location_ids)
        candidates.extend(entry.location_id for entry in movement_plan.routine_entries)
        candidates.extend(appt.location_id for appt in movement_plan.appointments)
    if default_routine is not None:
        candidates.extend(entry.location_id for entry in default_routine.routine_entries)
    return [
        loc_id
        for loc_id in _dedupe_ids(candidates)
        if loc_id != SECRET_ROUTINE_LOCATION_SENTINEL and loc_id in valid_location_ids
    ]


def _collect_appointment_contact_ids(
    character_id: str,
    movement_plan: MovementPlan | None,
    parties_by_id: Mapping[str, PartyRecord],
    persona_character_id: str | None,
) -> list[str]:
    if movement_plan is None:
        return []
    contacts: list[str] = []
    for appt in movement_plan.appointments:
        for attendee in appt.meeting_with:
            if attendee.kind == "player":
                resolved = resolve_legacy_actor_id("player", persona_character_id)
                if resolved and not is_legacy_player_sentinel(resolved):
                    contacts.append(resolved)
            elif attendee.kind == "character":
                if attendee.id:
                    contacts.append(attendee.id)
            elif attendee.kind == "party":
                party = parties_by_id.get(attendee.id)
                raw_members = party.member_ids if party is not None else attendee.fallback_member_ids
                for raw_mid in raw_members:
                    resolved = resolve_legacy_actor_id(raw_mid, persona_character_id)
                    if resolved and not is_legacy_player_sentinel(resolved):
                        contacts.append(resolved)
    return [cid for cid in _dedupe_ids(contacts) if cid != character_id]


def seed_character_discovered_state(
    *,
    character_id: str,
    start_location_id: str,
    world: WorldRecord,
    equipped: Sequence[ItemInstance] = (),
    inventory: Sequence[ItemInstance] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    movement_plan: MovementPlan | None = None,
    default_routine: CharacterDefaultRoutineSpec | None = None,
    peer_locations: Mapping[str, str] | None = None,
    in_transit_ids: AbstractSet[str] = frozenset(),
    parties: Sequence[PartyRecord] = (),
    persona_character_id: str | None = None,
    is_active_pov: bool = False,
    world_visited_location_ids: Sequence[str] = (),
    world_visited_container_ids: Sequence[str] = (),
    world_revealed_edge_ids: Sequence[str] = (),
    world_revealed_lore_ids: Sequence[str] = (),
    world_revealed_prop_ids: Sequence[str] = (),
    world_met_character_ids: Sequence[str] = (),
) -> CharacterDiscoveredState:
    """Deterministically seed Turn 0 / join baseline fog-of-war discovery state for an actor."""
    locations_by_id = {loc.id: loc for loc in world.locations}
    containers_by_id = {cont.id: cont for cont in world.containers}
    parties_by_id = {party.id: party for party in parties}

    item_unlocks = collect_item_unlock_overrides([*equipped, *inventory])
    clearance_overrides: list[MovementLinkOverride] = [*item_unlocks, *bypass_blocked_links]
    if movement_plan is not None:
        clearance_overrides.extend(movement_plan.bypass_blocked_links)
    if default_routine is not None:
        clearance_overrides.extend(default_routine.bypass_blocked_links)
    known_secret_overrides: list[MovementLinkOverride] = []
    if movement_plan is not None:
        known_secret_overrides.extend(movement_plan.known_secret_links)
    if default_routine is not None:
        known_secret_overrides.extend(default_routine.known_secret_links)
    all_secret_reveal_overrides = _dedupe_schema_link_overrides(
        [*clearance_overrides, *known_secret_overrides]
    )

    visited_locs: list[str] = [*world_visited_location_ids]
    if start_location_id and start_location_id in locations_by_id:
        visited_locs.append(start_location_id)
    revealed_edges: list[str] = [*world_revealed_edge_ids]

    for edge in world.edges:
        if edge.superseded_at_turn_id:
            continue
        unlocked_or_known = bool(
            all_secret_reveal_overrides
            and override_matches_edge(
                edge.from_location_id,
                edge.to_location_id,
                all_secret_reveal_overrides,
            )
        )
        if edge.is_secret and unlocked_or_known:
            revealed_edges.append(edge.id)
        if not is_active_pov and edge.from_location_id == start_location_id:
            if not edge.is_secret or unlocked_or_known:
                if edge.to_location_id in locations_by_id:
                    visited_locs.append(edge.to_location_id)

    if not is_active_pov:
        depth1_container_id = _find_depth1_container_id(
            start_location_id, locations_by_id, containers_by_id
        )
        if depth1_container_id is not None:
            for loc in world.locations:
                if loc.superseded_at_turn_id:
                    continue
                if (
                    _find_depth1_container_id(loc.id, locations_by_id, containers_by_id)
                    == depth1_container_id
                ):
                    visited_locs.append(loc.id)

        visited_locs.extend(
            _collect_plan_stop_location_ids(
                movement_plan, default_routine, locations_by_id.keys()
            )
        )

    dedup_visited_locs = _dedupe_ids(visited_locs)
    visited_containers: list[str] = [*world_visited_container_ids]
    for loc_id in dedup_visited_locs:
        visited_containers.extend(
            collect_ancestor_container_ids(loc_id, locations_by_id, containers_by_id)
        )

    met_ids: list[str] = [*world_met_character_ids]
    if peer_locations and start_location_id:
        for raw_peer_id, peer_loc_id in peer_locations.items():
            resolved_peer = resolve_legacy_actor_id(raw_peer_id, persona_character_id)
            if (
                not resolved_peer
                or resolved_peer == character_id
                or is_legacy_player_sentinel(resolved_peer)
            ):
                continue
            if peer_loc_id == start_location_id and resolved_peer not in in_transit_ids:
                met_ids.append(resolved_peer)

    for party in parties:
        resolved_members = [
            resolve_legacy_actor_id(mid, persona_character_id) or mid
            for mid in party.member_ids
        ]
        if character_id in resolved_members:
            for mid in resolved_members:
                if mid != character_id and not is_legacy_player_sentinel(mid):
                    met_ids.append(mid)

    met_ids.extend(
        _collect_appointment_contact_ids(
            character_id, movement_plan, parties_by_id, persona_character_id
        )
    )

    return CharacterDiscoveredState(
        visited_location_ids=dedup_visited_locs,
        visited_container_ids=_dedupe_ids(visited_containers),
        revealed_lore_ids=_dedupe_ids(world_revealed_lore_ids),
        revealed_edge_ids=_dedupe_ids(revealed_edges),
        revealed_prop_ids=_dedupe_ids(world_revealed_prop_ids),
        met_character_ids=[
            cid for cid in _dedupe_ids(met_ids) if cid != character_id
        ],
    )


def merge_discovered_states(
    base: CharacterDiscoveredState,
    incoming: CharacterDiscoveredState,
) -> CharacterDiscoveredState:
    """Return the deduplicated union of two CharacterDiscoveredState ledgers."""
    return CharacterDiscoveredState(
        visited_location_ids=_dedupe_ids(
            [*base.visited_location_ids, *incoming.visited_location_ids]
        ),
        visited_container_ids=_dedupe_ids(
            [*base.visited_container_ids, *incoming.visited_container_ids]
        ),
        revealed_lore_ids=_dedupe_ids(
            [*base.revealed_lore_ids, *incoming.revealed_lore_ids]
        ),
        revealed_edge_ids=_dedupe_ids(
            [*base.revealed_edge_ids, *incoming.revealed_edge_ids]
        ),
        revealed_prop_ids=_dedupe_ids(
            [*base.revealed_prop_ids, *incoming.revealed_prop_ids]
        ),
        met_character_ids=_dedupe_ids(
            [*base.met_character_ids, *incoming.met_character_ids]
        ),
    )


def resolve_legacy_discovered_state(
    raw_json: str | None,
    *,
    world_snapshot: WorldStateSnapshot | None = None,
    current_location_id: str | None = None,
    is_active_pov: bool = False,
) -> CharacterDiscoveredState:
    """Hydrate discovered_state with legacy fallback to world_state_snapshots when unpopulated."""
    parsed_dict: dict[str, Any] = {}
    if raw_json and raw_json.strip() and raw_json.strip() != "{}":
        try:
            loaded = json.loads(raw_json)
            if isinstance(loaded, dict):
                parsed_dict = loaded
        except (TypeError, ValueError):
            parsed_dict = {}

    if parsed_dict:
        return CharacterDiscoveredState.model_validate(parsed_dict)

    if is_active_pov and world_snapshot is not None:
        locs = list(world_snapshot.visited_location_ids)
        if current_location_id and current_location_id not in locs:
            locs.insert(0, current_location_id)
        return CharacterDiscoveredState(
            visited_location_ids=locs,
            visited_container_ids=list(world_snapshot.visited_container_ids),
            revealed_lore_ids=list(world_snapshot.revealed_lore_ids),
            revealed_edge_ids=list(world_snapshot.revealed_edge_ids),
            revealed_prop_ids=list(world_snapshot.revealed_prop_ids),
            met_character_ids=list(world_snapshot.met_character_ids),
        )

    if current_location_id:
        return CharacterDiscoveredState(visited_location_ids=[current_location_id])
    return CharacterDiscoveredState()


def _safe_json_obj(raw_json: str | None) -> dict[str, Any]:
    if not raw_json or not raw_json.strip():
        return {}
    try:
        loaded = json.loads(raw_json)
        return loaded if isinstance(loaded, dict) else {}
    except (TypeError, ValueError):
        return {}


def _safe_json_list(raw_json: str | None) -> list[Any]:
    if not raw_json or not raw_json.strip():
        return []
    try:
        loaded = json.loads(raw_json)
        return loaded if isinstance(loaded, list) else []
    except (TypeError, ValueError):
        return []


def resolve_legacy_disclosures(
    *,
    raw_actor_disclosures_json: str | None,
    raw_actor_disclosure_provenance_json: str | None,
    raw_unlocked_persona_keys_json: str | None,
    raw_persona_knowledge_provenance_json: str | None,
    persona_character_id: str | None,
) -> tuple[dict[str, list[str]], dict[str, dict[str, Any]]]:
    """Hydrate pairwise actor_disclosures & provenance with fallback from legacy persona columns."""
    raw_disclosures = _safe_json_obj(raw_actor_disclosures_json)
    raw_prov = _safe_json_obj(raw_actor_disclosure_provenance_json)
    unlocked_persona_keys = [
        str(k).strip()
        for k in _safe_json_list(raw_unlocked_persona_keys_json)
        if str(k or "").strip()
    ]
    legacy_prov = _safe_json_obj(raw_persona_knowledge_provenance_json)

    clean_persona = (persona_character_id or "").strip() or None
    legacy_bucket: dict[str, list[str]] = (
        {clean_persona: unlocked_persona_keys}
        if clean_persona and unlocked_persona_keys
        else {}
    )
    normalized_disclosures = merge_actor_disclosure_maps(
        raw_disclosures,
        legacy_bucket,
        persona_character_id=clean_persona,
    )

    out_prov: dict[str, dict[str, Any]] = {}
    for raw_key, meta in raw_prov.items():
        if isinstance(meta, dict):
            clean_meta = dict(meta)
            learned_from = clean_meta.get("learned_from")
            if isinstance(learned_from, str) and clean_persona:
                clean_meta["learned_from"] = (
                    resolve_legacy_actor_id(learned_from, clean_persona) or learned_from
                )
            out_prov[str(raw_key)] = clean_meta

    if clean_persona and legacy_prov:
        for secret_key, meta in legacy_prov.items():
            if not isinstance(meta, dict):
                continue
            namespaced_key = f"{clean_persona}:{secret_key}"
            if namespaced_key in out_prov:
                continue
            clean_meta = dict(meta)
            learned_from = clean_meta.get("learned_from")
            if isinstance(learned_from, str):
                clean_meta["learned_from"] = (
                    resolve_legacy_actor_id(learned_from, clean_persona) or learned_from
                )
            out_prov[namespaced_key] = clean_meta

    return normalized_disclosures, out_prov


def resolve_effective_bypass_blocked_links(
    *,
    raw_state_bypass_json: str | None,
    raw_legacy_persona_bypass_json: str | None = None,
) -> list[MovementLinkOverride]:
    """Hydrate bypass_blocked_links with fallback to legacy persona_turn_states when empty."""
    raw_list = _safe_json_list(raw_state_bypass_json)
    if not raw_list and raw_legacy_persona_bypass_json:
        raw_list = _safe_json_list(raw_legacy_persona_bypass_json)
    if not raw_list:
        return []
    parsed: list[MovementLinkOverride] = []
    for item in raw_list:
        try:
            parsed.append(MovementLinkOverride.model_validate(item))
        except Exception:
            continue
    return _dedupe_schema_link_overrides(parsed)[:64]


def resolve_pov_discovered_state_for_turn(
    campaign: CampaignRecord,
    turn: TurnNodeRecord,
) -> tuple[str | None, CharacterDiscoveredState, str]:
    """Return (active_pov_id, discovered_state, active_location_id) with legacy snapshot fallback."""
    active_pov_id = (
        campaign.active_pov_actor_id
        or campaign.persona_character_id
        or turn.pov_actor_id
    )
    pov_state = turn.character_states.get(active_pov_id) if active_pov_id else None
    ws = turn.world_snapshot
    if pov_state is not None:
        active_loc_id = pov_state.current_location_id or ws.active_location_id
        disc = pov_state.discovered_state
        visited_locs = _dedupe_ids(
            [*disc.visited_location_ids, *([active_loc_id] if active_loc_id else [])]
        )
        if visited_locs != disc.visited_location_ids:
            disc = disc.model_copy(update={"visited_location_ids": visited_locs})
        return active_pov_id, disc, active_loc_id
    active_loc_id = ws.active_location_id
    fallback_disc = CharacterDiscoveredState(
        visited_location_ids=_dedupe_ids(
            [*(ws.visited_location_ids or []), *([active_loc_id] if active_loc_id else [])]
        ),
        visited_container_ids=list(ws.visited_container_ids or []),
        revealed_lore_ids=list(ws.revealed_lore_ids or []),
        revealed_edge_ids=list(ws.revealed_edge_ids or []),
        revealed_prop_ids=list(ws.revealed_prop_ids or []),
        met_character_ids=list(ws.met_character_ids or []),
    )
    return active_pov_id, fallback_disc, active_loc_id


def sync_actor_discovered_field_conn(
    conn: sqlite3.Connection,
    *,
    turn_id: str,
    campaign_id: str,
    field_name: Literal["revealed_lore_ids", "revealed_edge_ids", "revealed_prop_ids"],
    values: Sequence[str],
) -> None:
    """Update a revealed_* list on the active POV actor's discovered_state_json."""
    camp_row = conn.execute(
        "SELECT COALESCE(active_pov_actor_id, persona_character_id) AS pov_id FROM campaigns WHERE id = ?",
        (campaign_id,),
    ).fetchone()
    pov_id = str(camp_row["pov_id"]).strip() if camp_row and camp_row["pov_id"] else None
    if not pov_id:
        return
    cs_row = conn.execute(
        "SELECT discovered_state_json FROM character_states WHERE turn_id = ? AND character_id = ?",
        (turn_id, pov_id),
    ).fetchone()
    if not cs_row:
        return
    disc_data = _safe_json_obj(cs_row["discovered_state_json"])
    disc_data[field_name] = _dedupe_ids(values)
    conn.execute(
        "UPDATE character_states SET discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
        (json.dumps(disc_data), turn_id, pov_id),
    )


def sync_post_clerk_pov_discoveries_conn(
    conn: sqlite3.Connection,
    *,
    turn_id: str,
    pov_actor_id: str | None,
    clerk_by_cid: Mapping[str, CharacterStateSnapshot],
    updated_world_snapshot: WorldStateSnapshot,
) -> None:
    """Keep active POV discovered_state and world_state_snapshots synchronized on Phase 5 commit."""
    if not pov_actor_id:
        return
    pov_st = clerk_by_cid.get(pov_actor_id)
    if pov_st is not None:
        disc = pov_st.discovered_state
        visited_locs = _dedupe_ids(
            [
                *disc.visited_location_ids,
                *([pov_st.current_location_id] if pov_st.current_location_id else []),
            ]
        )
        conn.execute(
            """
            UPDATE world_state_snapshots
            SET active_location_id = COALESCE(NULLIF(?, ''), active_location_id),
                visited_location_ids_json = ?,
                visited_container_ids_json = ?,
                revealed_lore_ids_json = ?,
                revealed_edge_ids_json = ?,
                revealed_prop_ids_json = ?,
                met_character_ids_json = ?
            WHERE turn_id = ?
            """,
            (
                pov_st.current_location_id,
                json.dumps(visited_locs),
                json.dumps(_dedupe_ids(disc.visited_container_ids)),
                json.dumps(_dedupe_ids(disc.revealed_lore_ids)),
                json.dumps(_dedupe_ids(disc.revealed_edge_ids)),
                json.dumps(_dedupe_ids(disc.revealed_prop_ids)),
                json.dumps(_dedupe_ids(disc.met_character_ids)),
                turn_id,
            ),
        )
        return

    cs_row = conn.execute(
        "SELECT current_location_id, discovered_state_json FROM character_states WHERE turn_id = ? AND character_id = ?",
        (turn_id, pov_actor_id),
    ).fetchone()
    if not cs_row:
        return
    existing_disc = resolve_legacy_discovered_state(
        cs_row["discovered_state_json"],
        current_location_id=cs_row["current_location_id"],
        is_active_pov=True,
    )
    next_loc = updated_world_snapshot.active_location_id or cs_row["current_location_id"]
    incoming_disc = CharacterDiscoveredState(
        visited_location_ids=_dedupe_ids(
            [*(updated_world_snapshot.visited_location_ids or []), *([next_loc] if next_loc else [])]
        ),
        visited_container_ids=list(updated_world_snapshot.visited_container_ids or []),
        revealed_lore_ids=list(updated_world_snapshot.revealed_lore_ids or []),
        revealed_edge_ids=list(updated_world_snapshot.revealed_edge_ids or []),
        revealed_prop_ids=list(updated_world_snapshot.revealed_prop_ids or []),
        met_character_ids=list(updated_world_snapshot.met_character_ids or []),
    )
    merged_disc = merge_discovered_states(existing_disc, incoming_disc)
    conn.execute(
        """
        UPDATE character_states
        SET current_location_id = ?, discovered_state_json = ?
        WHERE turn_id = ? AND character_id = ?
        """,
        (next_loc, merged_disc.model_dump_json(), turn_id, pov_actor_id),
    )
