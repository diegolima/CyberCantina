"""Campaign creation and mid-campaign character routine validation/building helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.db.repos.base import ForbiddenMovementPlanError
from app.engine.movement import (
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    is_world_clock_parseable,
)
from app.schemas.character import CharacterRecord
from app.schemas.party import (
    MovementLinkOverride,
    MovementPlan,
    StartingNpcPartySpec,
    StartingRoutineSpec,
)
from app.schemas.world import WorldRecord


def authored_default_stop_ids(char: CharacterRecord | None, world_id: str) -> set[str]:
    """Return authored default routine stop IDs when char is linked to world_id."""
    if char is None or char.world_id != world_id or char.default_routine is None:
        return set()
    return {entry.location_id for entry in char.default_routine.routine_entries}


def _resolve_inherited_link_overrides(
    *,
    spec: StartingRoutineSpec,
    char: CharacterRecord | None,
    world_id: str,
    non_secret_reachable_ids: set[str],
) -> tuple[list[MovementLinkOverride], list[MovementLinkOverride]]:
    """Attach stored link overrides only when inherited and justified by submitted stops."""
    if (
        not spec.inherit_default_link_overrides
        or char is None
        or char.world_id != world_id
        or char.default_routine is None
    ):
        return [], []
    has_non_reachable_stop = any(
        entry.location_id not in non_secret_reachable_ids for entry in spec.routine_entries
    )
    known_secret = (
        list(char.default_routine.known_secret_links) if has_non_reachable_stop else []
    )
    bypass_blocked = list(char.default_routine.bypass_blocked_links)
    return known_secret, bypass_blocked


def validate_campaign_starting_routines(
    *,
    world: WorldRecord,
    player_loc_id: str,
    all_char_ids: Sequence[str],
    assigned_party_members: set[str],
    normalized_npc_parties: Sequence[StartingNpcPartySpec],
    character_routines: Mapping[str, Any] | None,
    characters_by_id: Mapping[str, CharacterRecord],
) -> tuple[set[str], dict[str, StartingRoutineSpec]]:
    """Validate Step 3 NPC-party and solo starting routines against Turn-0 visibility."""
    valid_loc_ids = {loc.id for loc in world.locations}
    non_secret_reachable_ids = compute_non_secret_reachable_location_ids(
        world.locations,
        world.edges,
        start_location_id=player_loc_id,
    )
    has_any_routine = bool(character_routines) or any(
        spec.routine is not None for spec in normalized_npc_parties
    )
    if has_any_routine:
        if not is_world_clock_parseable(world.global_rules.starting_timestamp):
            raise ValueError(
                "Clock-driven routines require a canonical YYYY-MM-DD HH:MM starting world clock."
            )
        has_library_routine = any(
            getattr(characters_by_id.get(cid), "character_scope", "library") != "world_bundled"
            for cid in (character_routines or {})
        ) or any(spec.routine is not None for spec in normalized_npc_parties)
        if has_library_routine and len(non_secret_reachable_ids) < 2:
            raise ValueError(
                "Starting routines require at least 2 reachable locations in this world."
            )
        if not has_library_routine and len(valid_loc_ids) < 2:
            raise ValueError(
                "Starting routines require at least 2 locations in this world."
            )

    def _validate_routine(
        spec: StartingRoutineSpec,
        *,
        allowed_secret_ids: set[str] | None = None,
    ) -> None:
        allowed_secret = allowed_secret_ids or set()
        for entry in spec.routine_entries:
            if entry.location_id not in valid_loc_ids:
                raise ValueError(
                    f"Unknown starting routine stop '{entry.location_id}' for world '{world.id}'."
                )
            if (
                entry.location_id not in non_secret_reachable_ids
                and entry.location_id not in allowed_secret
            ):
                raise ForbiddenMovementPlanError(
                    f"Starting routine stop '{entry.location_id}' is gated behind an undiscovered secret passage."
                )

    for npc_spec in normalized_npc_parties:
        if npc_spec.routine is not None:
            _validate_routine(npc_spec.routine)

    validated_solo: dict[str, StartingRoutineSpec] = {}
    all_char_set = set(all_char_ids)
    for cid, raw_spec in (character_routines or {}).items():
        if cid not in all_char_set:
            raise ValueError(
                f"Starting routine references non-participant character '{cid}'."
            )
        if cid in assigned_party_members:
            raise ValueError(
                f"Character '{cid}' belongs to a starting party and cannot take a solo starting routine."
            )
        spec = (
            raw_spec
            if isinstance(raw_spec, StartingRoutineSpec)
            else StartingRoutineSpec.model_validate(raw_spec)
        )
        target_char = characters_by_id.get(cid)
        is_world_bundled = (
            target_char is not None and target_char.character_scope == "world_bundled"
        )
        _validate_routine(
            spec,
            allowed_secret_ids=(
                valid_loc_ids
                if is_world_bundled
                else authored_default_stop_ids(target_char, world.id)
            ),
        )
        validated_solo[cid] = spec

    return non_secret_reachable_ids, validated_solo


def build_campaign_starting_routine_plans(
    *,
    world: WorldRecord,
    player_loc_id: str,
    loc_map: Mapping[str, str],
    all_char_ids: Sequence[str],
    assigned_party_members: set[str],
    normalized_npc_parties: Sequence[StartingNpcPartySpec],
    character_routines: Mapping[str, Any] | None,
    characters_by_id: Mapping[str, CharacterRecord],
) -> tuple[list[MovementPlan | None], dict[str, MovementPlan]]:
    """Validate Step 3 routines and build Turn-0 MovementPlan objects."""
    valid_loc_ids = {loc.id for loc in world.locations}
    non_secret_reachable_ids, validated_solo = validate_campaign_starting_routines(
        world=world,
        player_loc_id=player_loc_id,
        all_char_ids=all_char_ids,
        assigned_party_members=assigned_party_members,
        normalized_npc_parties=normalized_npc_parties,
        character_routines=character_routines,
        characters_by_id=characters_by_id,
    )

    starting_party_plans: list[MovementPlan | None] = []
    for npc_spec in normalized_npc_parties:
        if npc_spec.routine is not None:
            starting_party_plans.append(
                build_movement_plan(
                    current_location_id=npc_spec.location_id or player_loc_id,
                    edges=world.edges,
                    valid_location_ids=valid_loc_ids,
                    unit_speed_modifier=npc_spec.routine.unit_speed_modifier,
                    player_location_id=player_loc_id,
                    mode="routine",
                    routine_entries=npc_spec.routine.routine_entries,
                    world_timestamp=world.global_rules.starting_timestamp,
                )
            )
        else:
            starting_party_plans.append(None)

    solo_routine_plans: dict[str, MovementPlan] = {}
    for cid, spec in validated_solo.items():
        known_secret, bypass_blocked = _resolve_inherited_link_overrides(
            spec=spec,
            char=characters_by_id.get(cid),
            world_id=world.id,
            non_secret_reachable_ids=non_secret_reachable_ids,
        )
        solo_routine_plans[cid] = build_movement_plan(
            current_location_id=loc_map.get(cid, player_loc_id),
            edges=world.edges,
            valid_location_ids=valid_loc_ids,
            unit_speed_modifier=spec.unit_speed_modifier,
            player_location_id=player_loc_id,
            mode="routine",
            routine_entries=spec.routine_entries,
            world_timestamp=world.global_rules.starting_timestamp,
            known_secret_links=known_secret,
            bypass_blocked_links=bypass_blocked,
        )

    return starting_party_plans, solo_routine_plans


def build_joined_character_default_routine_plan(
    *,
    char: CharacterRecord,
    campaign_world_id: str,
    world: WorldRecord,
    target_loc_id: str,
    active_loc_id: str,
    world_timestamp: str | None,
) -> MovementPlan | None:
    """Resolve and build a character's default_routine MovementPlan on mid-campaign join."""
    if char.world_id != campaign_world_id or char.default_routine is None:
        return None
    if not is_world_clock_parseable(world_timestamp):
        return None
    valid_loc_ids = {loc.id for loc in world.locations}
    valid_edge_pairs = {(e.from_location_id, e.to_location_id) for e in world.edges}
    kept_entries = [
        e for e in char.default_routine.routine_entries if e.location_id in valid_loc_ids
    ]
    if not kept_entries:
        return None

    def _filter_overrides(ovs: Sequence[MovementLinkOverride]) -> list[MovementLinkOverride]:
        out: list[MovementLinkOverride] = []
        for ov in ovs:
            if (
                ov.from_location_id in valid_loc_ids
                and ov.to_location_id in valid_loc_ids
                and (
                    (ov.from_location_id, ov.to_location_id) in valid_edge_pairs
                    or (ov.bidirectional and (ov.to_location_id, ov.from_location_id) in valid_edge_pairs)
                )
            ):
                out.append(ov)
        return out

    return build_movement_plan(
        current_location_id=target_loc_id,
        edges=world.edges,
        valid_location_ids=valid_loc_ids,
        unit_speed_modifier=char.default_routine.unit_speed_modifier,
        player_location_id=active_loc_id,
        mode="routine",
        routine_entries=kept_entries,
        world_timestamp=world_timestamp,
        known_secret_links=_filter_overrides(char.default_routine.known_secret_links),
        bypass_blocked_links=_filter_overrides(char.default_routine.bypass_blocked_links),
    )
