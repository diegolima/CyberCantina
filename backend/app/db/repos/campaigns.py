"""Campaign creation, membership, and prompt preset assignment."""

from __future__ import annotations

import json
from typing import Any
import uuid
from collections.abc import Sequence

from app.engine.affective_engine import seed_initial_care_state
from app.engine.movement import build_movement_plan, is_world_clock_parseable
from app.engine.parties import default_party_name, elect_party_leader
from app.schemas.character import (
    CharacterJoinEntryMode,
    CharacterJoinMetadata,
    CharacterObjective,
    CharacterStateSnapshot,
    CognitionBlock,
    dump_items_json,
)
from app.schemas.party import (
    USER_PARTY_MEMBER_ID,
    MovementPlan,
    PartyRecord,
    StartingNpcPartySpec,
    StartingRoutineSpec,
)
from app.schemas.persona import PersonaRecord, get_default_persona
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    CampaignWorldSettings,
    NarrativeVoice,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.db.repos.arrival_descriptions import build_first_visit_arrival_bundle
from app.db.repos.base import (
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    _delete_campaign_rows,
    _dump_arc_objective_json,
    _dump_care_state_json,
    _dump_join_meta_json,
    _dump_movement_plan_json,
    utc_now_iso,
)


def compute_continuous_stay_start(
    branch_turns: Sequence[TurnNodeRecord],
    active_location_id: str,
) -> tuple[str, int]:
    """Return (earliest_turn_id, earliest_depth_index) for the unbroken suffix at active_location_id."""
    if not branch_turns:
        raise ValueError("Cannot compute continuous stay without branch turns.")
    suffix: list[TurnNodeRecord] = []
    for turn in reversed(branch_turns):
        if turn.world_snapshot.active_location_id != active_location_id:
            break
        suffix.append(turn)
    if not suffix:
        earliest = branch_turns[-1]
        return earliest.id, int(earliest.depth_index)
    suffix.reverse()
    non_arrival = [t for t in suffix if t.actor_id != "__arrival__"]
    earliest = non_arrival[0] if non_arrival else suffix[0]
    return earliest.id, int(earliest.depth_index)


def _seed_objective_at_depth(char, depth: int):
    base_obj = getattr(char.baseline_psyche, "default_objective", None)
    if base_obj is None:
        return None
    return base_obj.model_copy(update={"set_at_turn_depth": max(0, int(depth))})


def resolve_default_narrative_voice(
    char_count: int,
    start_focus: str | None,
) -> NarrativeVoice:
    """Resolve default campaign narrative voice from character count and start focus."""
    if char_count == 1 and (start_focus or "character") == "character":
        return "first_person"
    return "storyteller"


class CampaignsMixin:
    """Campaign creation, membership, and prompt preset assignment."""

    def register_campaign_character(
        self,
        campaign_id: str,
        character_id: str,
        joined_at_turn_id: str | None = None,
    ) -> None:
        """Record that character_id has been used in campaign_id."""
        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO campaign_characters (
                    campaign_id, character_id, joined_at_turn_id, created_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (campaign_id, character_id, joined_at_turn_id, now),
            )
            conn.commit()
        finally:
            conn.close()

    def create_campaign(
        self,
        *,
        name: str,
        world_id: str,
        character_id: str,
        character_ids: list[str] | None = None,
        character_locations: dict[str, str] | None = None,
        opening_prose: str | None = None,
        campaign_id: str | None = None,
        persona_id: str | None = None,
        prompt_preset_id: str | None = None,
        owner_id: str | None = None,
        actor_id: str | None = None,
        start_focus: str | None = None,
        skip_turn_0_cognition: bool = True,
        start_in_party_character_ids: list[str] | None = None,
        starting_npc_parties: Sequence[StartingNpcPartySpec] | None = None,
        character_routines: dict[str, StartingRoutineSpec] | None = None,
        narrative_voice: NarrativeVoice | None = None,
    ) -> CampaignRecord:
        """Create a new campaign and initialize Turn 0 (opening scene snapshot)."""
        camp_id = campaign_id or f"camp_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        world = self.get_world(world_id, base_only=True, owner_id=owner_id)
        if world.pending_deletion:
            raise ValueError(
                f"World '{world_id}' is archived or deleted and cannot be used to start a new campaign."
            )
        character = self.get_character(character_id, owner_id=owner_id)
        if character.pending_deletion:
            raise ValueError(
                f"Character '{character_id}' is archived or deleted and cannot be used to start a new campaign."
            )

        persona: PersonaRecord | None = None
        persona_snapshot_json: str | None = None
        if persona_id:
            persona = self.get_persona(persona_id, owner_id=owner_id)
        if not persona:
            if owner_id:
                persona = self.ensure_default_persona_for_user(owner_id)
                persona_id = persona.id
            else:
                conn = self._connect()
                try:
                    first_user = conn.execute("SELECT id FROM users ORDER BY created_at ASC LIMIT 1").fetchone()
                finally:
                    conn.close()
                if first_user:
                    persona = self.ensure_default_persona_for_user(first_user["id"])
                    persona_id = persona.id
                else:
                    persona = get_default_persona(owner_id="default_user")
                    persona_id = None
        persona_snapshot_json = persona.model_dump_json() if persona else None

        all_char_ids: list[str] = [character_id]
        for cid in character_ids or []:
            if cid not in all_char_ids:
                all_char_ids.append(cid)

        extra_characters = [
            self.get_character(cid, owner_id=owner_id)
            for cid in all_char_ids
            if cid != character_id
        ]
        for extra_char in extra_characters:
            if extra_char.pending_deletion:
                raise ValueError(
                    f"Character '{extra_char.id}' is archived or deleted and cannot be used to start a new campaign."
                )

        start_loc = next(
            (loc for loc in world.locations if loc.is_starting_location),
            world.locations[0],
        )
        player_loc_id = start_loc.id
        valid_loc_ids = {loc.id for loc in world.locations}
        loc_map = {
            cid: lid
            for cid, lid in (character_locations or {}).items()
            if cid in all_char_ids
        }
        for cid, lid in loc_map.items():
            if lid not in valid_loc_ids:
                raise ValueError(
                    f"Unknown starting location '{lid}' for character '{cid}'."
                )
        valid_start_party_ids = [
            cid
            for cid in dict.fromkeys(start_in_party_character_ids or [])
            if cid in all_char_ids and cid != USER_PARTY_MEMBER_ID
        ]
        for party_cid in valid_start_party_ids:
            loc_map[party_cid] = player_loc_id

        normalized_npc_parties: list[StartingNpcPartySpec] = []
        assigned_npc_members: set[str] = set(valid_start_party_ids)
        for spec in starting_npc_parties or []:
            valid_members = [
                mid for mid in spec.member_ids if mid in all_char_ids and mid not in assigned_npc_members
            ]
            if len(valid_members) < 2:
                continue
            assigned_npc_members.update(valid_members)
            party_loc_id = spec.location_id or player_loc_id
            if party_loc_id not in valid_loc_ids:
                raise ValueError(
                    f"Unknown starting location '{party_loc_id}' for starting NPC party."
                )
            party_leader_id = spec.leader_id if spec.leader_id in valid_members else valid_members[0]
            normalized_spec = spec.model_copy(
                update={
                    "member_ids": valid_members,
                    "location_id": party_loc_id,
                    "leader_id": party_leader_id,
                }
            )
            normalized_npc_parties.append(normalized_spec)
            for mid in valid_members:
                loc_map[mid] = party_loc_id

        primary_char_loc_id = loc_map.get(character.id, player_loc_id)

        spawn_pool_ids = {player_loc_id} | {
            loc.id for loc in world.locations if getattr(loc, "is_character_starting_location", False)
        }
        has_any_routine = bool(character_routines) or any(
            spec.routine is not None for spec in normalized_npc_parties
        )
        if has_any_routine:
            if not is_world_clock_parseable(world.global_rules.starting_timestamp):
                raise ValueError(
                    "Clock-driven routines require a canonical YYYY-MM-DD HH:MM starting world clock."
                )
            if len(spawn_pool_ids) < 2:
                raise ValueError(
                    "Starting routines require at least 2 starting locations in this world."
                )

        def _validate_routine_stops(spec: StartingRoutineSpec) -> None:
            for entry in spec.routine_entries:
                if entry.location_id not in valid_loc_ids:
                    raise ValueError(
                        f"Unknown starting routine stop '{entry.location_id}' for world '{world.id}'."
                    )
                if entry.location_id not in spawn_pool_ids:
                    raise ForbiddenMovementPlanError(
                        f"Starting routine stop '{entry.location_id}' is restricted to character starting locations."
                    )

        starting_party_plans: list[MovementPlan | None] = []
        for npc_spec in normalized_npc_parties:
            if npc_spec.routine is not None:
                _validate_routine_stops(npc_spec.routine)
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
        for cid, raw_spec in (character_routines or {}).items():
            if cid not in all_char_ids:
                raise ValueError(
                    f"Starting routine references non-participant character '{cid}'."
                )
            if cid in assigned_npc_members:
                raise ValueError(
                    f"Character '{cid}' belongs to a starting party and cannot take a solo starting routine."
                )
            spec = (
                raw_spec
                if isinstance(raw_spec, StartingRoutineSpec)
                else StartingRoutineSpec.model_validate(raw_spec)
            )
            _validate_routine_stops(spec)
            solo_routine_plans[cid] = build_movement_plan(
                current_location_id=loc_map.get(cid, player_loc_id),
                edges=world.edges,
                valid_location_ids=valid_loc_ids,
                unit_speed_modifier=spec.unit_speed_modifier,
                player_location_id=player_loc_id,
                mode="routine",
                routine_entries=spec.routine_entries,
                world_timestamp=world.global_rules.starting_timestamp,
            )

        effective_actor_id = actor_id or character.id
        effective_start_focus = start_focus or (
            "world" if effective_actor_id == "__narrator__" else "character"
        )
        if effective_start_focus == "character" and primary_char_loc_id != player_loc_id:
            raise ValueError(
                "Character Greeting requires the focused character to start in the same location as the player."
            )
        effective_narrative_voice = narrative_voice or resolve_default_narrative_voice(
            len(all_char_ids), effective_start_focus
        )
        camp_world_settings = CampaignWorldSettings(
            describe_on_first_visit=getattr(
                world.global_rules, "describe_on_first_visit", True
            ),
            auto_spawn_props_on_search_crit=getattr(
                world.global_rules, "auto_spawn_props_on_search_crit", False
            ),
            auto_extract_party_routines=getattr(
                world.global_rules, "auto_extract_party_routines", False
            ),
            narrative_voice=effective_narrative_voice,
        )

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO campaigns (id, owner_id, name, world_id, character_id, persona_id, persona_snapshot_json, active_leaf_turn_id, prompt_preset_id, world_settings_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    camp_id,
                    owner_id,
                    name,
                    world_id,
                    character_id,
                    persona_id,
                    persona_snapshot_json,
                    prompt_preset_id,
                    camp_world_settings.model_dump_json(),
                    now,
                ),
            )
            for cid in all_char_ids:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_characters (
                        campaign_id, character_id, joined_at_turn_id, created_at
                    )
                    VALUES (?, ?, NULL, ?)
                    """,
                    (camp_id, cid, now),
                )
            conn.commit()
        finally:
            conn.close()

        # Seed root turn (Turn 0) so every branch has a root state snapshot
        primary_loc = self.get_location(player_loc_id)
        if opening_prose and opening_prose.strip():
            root_prose = opening_prose.strip()
        elif effective_start_focus == "world":
            world_starting_msg = (primary_loc.starting_message or "").strip()
            root_prose = (
                world_starting_msg
                or f"*{primary_loc.name} serves as the starting threshold. {primary_loc.description}*"
            )
        elif character.initial_message and character.initial_message.strip():
            root_prose = (
                character.initial_message.strip()
                .replace("{location_name}", primary_loc.name)
                .replace("{location_summary}", primary_loc.summary)
                .replace("{location_description}", primary_loc.description)
                .replace("{world_name}", world.name)
                .replace("{character_name}", character.name)
            )
        else:
            root_prose = (
                f"*{character.name} stands inside {primary_loc.name}. {primary_loc.description}*\n\n"
                f"\"You're late,\" {character.name} says quietly, eyes scanning the room."
            )

        char_init_msg = (character.initial_message or "").strip()
        has_custom_opening = bool(opening_prose and opening_prose.strip())
        skip_turn_0_location_card = (not has_custom_opening) and (
            "{location_description}" in char_init_msg or not char_init_msg
        )
        root_cards, root_media, root_visited_ids, root_visited_container_ids = (
            build_first_visit_arrival_bundle(
                target_location=primary_loc,
                containers=world.containers,
                locations=world.locations,
                prev_visited_locations=[],
                prev_visited_containers=[],
                describe_on_first_visit=camp_world_settings.describe_on_first_visit,
                skip_location_card=skip_turn_0_location_card,
                suppress_cards=(effective_start_focus == "world"),
                emit_media=True,
            )
        )

        char_name_map = {character.id: character.name, **{c.id: c.name for c in extra_characters}}
        root_turn_id = f"turn_{uuid.uuid4().hex[:10]}"
        root_parties: list[PartyRecord] = (
            [
                PartyRecord(
                    id=f"party_{uuid.uuid4().hex[:8]}",
                    name="Your Party",
                    member_ids=[USER_PARTY_MEMBER_ID, *valid_start_party_ids],
                    leader_id=USER_PARTY_MEMBER_ID,
                    location_id=player_loc_id,
                    formed_at_turn_id=root_turn_id,
                )
            ]
            if valid_start_party_ids
            else []
        )
        for npc_spec, p_plan in zip(normalized_npc_parties, starting_party_plans, strict=True):
            root_parties.append(
                PartyRecord(
                    id=f"party_{uuid.uuid4().hex[:8]}",
                    name=npc_spec.name or default_party_name(npc_spec.member_ids, char_name_map),
                    member_ids=list(npc_spec.member_ids),
                    leader_id=npc_spec.leader_id or npc_spec.member_ids[0],
                    location_id=npc_spec.location_id or player_loc_id,
                    shared_goal=npc_spec.shared_goal,
                    formed_at_turn_id=root_turn_id,
                    movement_plan=p_plan,
                )
            )
        root_snapshot = WorldStateSnapshot(
            turn_id=root_turn_id,
            world_timestamp=world.global_rules.starting_timestamp,
            active_location_id=player_loc_id,
            scene_flags=["Scene Opening"],
            campaign_elapsed_minutes=0,
            visited_location_ids=root_visited_ids,
            visited_container_ids=root_visited_container_ids,
            parties=root_parties,
        )
        root_care = seed_initial_care_state(
            character.baseline_psyche,
            initial_elapsed_minutes=0,
        )
        root_char_state = CharacterStateSnapshot(
            turn_id=root_turn_id,
            character_id=character.id,
            current_location_id=primary_char_loc_id,
            mood_label=character.baseline_psyche.mood_label,
            valence=character.baseline_psyche.valence,
            arousal=character.baseline_psyche.arousal,
            active_want=character.baseline_psyche.default_want,
            active_plan=character.baseline_psyche.default_plan,
            arc_objective=_seed_objective_at_depth(character, 0),
            relationship_notes={"user": "Acquaintance / Uncertain trust"},
            equipped=list(character.equipped),
            inventory=list(character.inventory),
            care_state=root_care,
            movement_plan=solo_routine_plans.get(character.id),
        )
        extra_states = [
            CharacterStateSnapshot(
                turn_id=root_turn_id,
                character_id=extra_char.id,
                current_location_id=loc_map.get(extra_char.id, player_loc_id),
                mood_label=extra_char.baseline_psyche.mood_label,
                valence=extra_char.baseline_psyche.valence,
                arousal=extra_char.baseline_psyche.arousal,
                active_want=extra_char.baseline_psyche.default_want,
                active_plan=extra_char.baseline_psyche.default_plan,
                arc_objective=_seed_objective_at_depth(extra_char, 0),
                relationship_notes={"user": "Acquaintance / Uncertain trust"},
                equipped=list(extra_char.equipped),
                inventory=list(extra_char.inventory),
                care_state=seed_initial_care_state(
                    extra_char.baseline_psyche,
                    initial_elapsed_minutes=0,
                ),
                movement_plan=solo_routine_plans.get(extra_char.id),
            )
            for extra_char in extra_characters
        ]

        if skip_turn_0_cognition:
            root_cognition = CognitionBlock(skipped=True)
            root_cognitions = {}
        else:
            root_cognitions = {}
            if primary_char_loc_id == player_loc_id:
                root_cognition = CognitionBlock(
                    recall=f"Standing in {primary_loc.name}, keeping watch.",
                    feeling=character.baseline_psyche.mood_label,
                    valence=character.baseline_psyche.valence,
                    arousal=character.baseline_psyche.arousal,
                    want=character.baseline_psyche.default_want,
                    plan=character.baseline_psyche.default_plan,
                )
                root_cognitions[character.id] = root_cognition
            else:
                root_cognition = CognitionBlock(skipped=True)
            for extra_char in extra_characters:
                if loc_map.get(extra_char.id, player_loc_id) == player_loc_id:
                    root_cognitions[extra_char.id] = CognitionBlock(
                        recall=f"Standing in {primary_loc.name}, observing.",
                        feeling=extra_char.baseline_psyche.mood_label,
                        valence=extra_char.baseline_psyche.valence,
                        arousal=extra_char.baseline_psyche.arousal,
                        want=extra_char.baseline_psyche.default_want,
                        plan=extra_char.baseline_psyche.default_plan,
                    )

        cognition_names = char_name_map
        effective_actor_id = actor_id or character.id
        speaker_list = (
            ([character.id] if primary_char_loc_id == player_loc_id else [])
            + [s.character_id for s in extra_states if s.current_location_id == player_loc_id]
        )

        self.save_turn_node(
            turn_id=root_turn_id,
            campaign_id=camp_id,
            parent_turn_id=None,
            depth_index=0,
            user_message="[Scene Start]",
            actor_id=effective_actor_id,
            raw_prose=root_prose,
            cognition=root_cognition,
            cognitions=root_cognitions,
            cognition_character_names=cognition_names,
            pre_turn=PreTurnAnalysis(
                active_speaker_id=(
                    character.id
                    if effective_actor_id != "__narrator__"
                    else (speaker_list[0] if speaker_list else None)
                ),
                speaker_order=speaker_list,
            ),
            world_snapshot=root_snapshot,
            character_state=root_char_state,
            extra_character_states=extra_states,
            recalled_items=[],
            post_turn=(
                PostTurnStateDelta(
                    elapsed_minutes=0,
                    first_visit_cards=root_cards,
                    first_visit_media=root_media,
                )
                if (root_cards or root_media)
                else None
            ),
        )
        if persona:
            self.save_campaign_persona_turn_state(
                root_turn_id,
                persona.equipped,
                persona.inventory,
            )
        return self.get_campaign(camp_id)

    def add_character_to_campaign(
        self,
        campaign_id: str,
        character_id: str,
        location_id: str | None = None,
        *,
        entry_mode: CharacterJoinEntryMode = "arrived",
        arc_objective_summary: str | None = None,
        arc_objective_deadline: str | None = None,
        arc_objective_set: bool = False,
        active_want: str | None = None,
        active_plan: str | None = None,
        movement_plan_spec: dict[str, Any] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Register an additional character in an active campaign and initialize their state at the current leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no active leaf turn")
        char = self.get_character(character_id, owner_id=owner_id)
        if char.pending_deletion:
            raise ValueError(
                f"Character '{character_id}' is archived or deleted and cannot be added to a campaign."
            )
        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        if character_id in leaf_turn.character_states:
            raise CharacterAlreadyInBranchError(
                f"Character '{character_id}' is already active on this branch."
            )

        active_loc_id = leaf_turn.world_snapshot.active_location_id
        target_loc_id = (location_id or "").strip() or active_loc_id

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
        )
        valid_locs_by_id = {loc.id: loc for loc in world.locations}
        if target_loc_id not in valid_locs_by_id:
            # Verify whether target_loc_id exists in another owner-accessible world (422) vs missing/foreign (404)
            conn_chk = self._connect()
            try:
                loc_row = conn_chk.execute(
                    """
                    SELECT w.owner_id
                    FROM location_nodes l
                    JOIN worlds w ON w.id = l.world_id
                    WHERE l.id = ?
                    """,
                    (target_loc_id,),
                ).fetchone()
            finally:
                conn_chk.close()
            if loc_row is not None and (owner_id is None or loc_row["owner_id"] == owner_id):
                raise ValueError(
                    f"Location '{target_loc_id}' does not belong to world '{campaign.world_id}'."
                )
            raise KeyError(f"Location '{target_loc_id}' not found")

        unlock_lore = bool(campaign.world_settings.unlock_lore)
        if not unlock_lore:
            reachable_ids = self._resolve_player_reachable_ids(
                world=world, leaf_turn=leaf_turn
            )
            if target_loc_id not in reachable_ids:
                raise ForbiddenMovementPlanError(
                    f"Target location '{target_loc_id}' is gated behind an undiscovered secret passage."
                )

        if entry_mode == "present_for_stay" and target_loc_id != active_loc_id:
            raise ValueError(
                "Continuous-stay context ('present_for_stay') is only valid when placing a character in the current location."
            )

        built_plan: MovementPlan | None = None
        if movement_plan_spec and not movement_plan_spec.get("clear", False):
            if target_loc_id == active_loc_id:
                raise ValueError(
                    "Off-screen movement plans cannot be assigned when placing a character in the current room."
                )
            built_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=unlock_lore,
                unit_location_id=target_loc_id,
                mode=movement_plan_spec.get("mode", "manual"),
                target_location_ids=list(movement_plan_spec.get("target_location_ids") or []),
                routine_entries=list(movement_plan_spec.get("routine_entries") or []),
                loop=bool(movement_plan_spec.get("loop", False)),
                dwell_minutes=int(movement_plan_spec.get("dwell_minutes") or 0),
                unit_speed_modifier=float(movement_plan_spec.get("unit_speed_modifier") or 1.0),
                known_secret_links=movement_plan_spec.get("known_secret_links"),
                bypass_blocked_links=movement_plan_spec.get("bypass_blocked_links"),
            )

        if arc_objective_set:
            clean_summary = (arc_objective_summary or "").strip()
            if not clean_summary:
                joined_objective = None
            else:
                clean_deadline = (arc_objective_deadline or "").strip() or None
                joined_objective = CharacterObjective(
                    summary=clean_summary,
                    deadline_cue=clean_deadline,
                    set_at_turn_depth=max(0, int(leaf_turn.depth_index)),
                )
        else:
            joined_objective = _seed_objective_at_depth(char, leaf_turn.depth_index)

        resolved_want = (active_want or "").strip() or char.baseline_psyche.default_want
        resolved_plan = (active_plan or "").strip() or char.baseline_psyche.default_plan

        if entry_mode == "present_for_stay":
            witness_tid, witness_depth = compute_continuous_stay_start(
                branch_turns, target_loc_id
            )
            join_meta = CharacterJoinMetadata(
                joined_at_turn_id=leaf_turn.id,
                joined_at_depth=max(0, int(leaf_turn.depth_index)),
                join_location_id=target_loc_id,
                entry_mode="present_for_stay",
                witness_from_turn_id=witness_tid,
                witness_from_depth=witness_depth,
                arrival_cue_pending=False,
            )
        else:
            join_meta = CharacterJoinMetadata(
                joined_at_turn_id=leaf_turn.id,
                joined_at_depth=max(0, int(leaf_turn.depth_index)),
                join_location_id=target_loc_id,
                entry_mode="arrived",
                witness_from_turn_id=None,
                witness_from_depth=None,
                arrival_cue_pending=(target_loc_id == active_loc_id),
            )

        joined_care = seed_initial_care_state(
            char.baseline_psyche,
            initial_elapsed_minutes=leaf_turn.world_snapshot.campaign_elapsed_minutes,
        )
        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO campaign_characters (
                    campaign_id, character_id, joined_at_turn_id, created_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (campaign_id, char.id, leaf_turn.id, now),
            )
            conn.execute(
                """
                INSERT INTO character_states (
                    turn_id, character_id, current_location_id, mood_label,
                    valence, arousal, active_want, active_plan, relationship_notes_json,
                    equipped_json, inventory_json, affective_state_json, arc_objective_json,
                    movement_plan_json, join_meta_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    leaf_turn.id,
                    char.id,
                    target_loc_id,
                    char.baseline_psyche.mood_label,
                    char.baseline_psyche.valence,
                    char.baseline_psyche.arousal,
                    resolved_want,
                    resolved_plan,
                    json.dumps({"user": "Acquaintance / Uncertain trust"}),
                    dump_items_json(char.equipped),
                    dump_items_json(char.inventory),
                    _dump_care_state_json(joined_care),
                    _dump_arc_objective_json(joined_objective),
                    _dump_movement_plan_json(built_plan),
                    _dump_join_meta_json(join_meta),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def remove_leaf_added_character(
        self,
        campaign_id: str,
        character_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Undo adding a character on the current leaf turn before any subsequent turn advances."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no active leaf turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(
                f"Character '{character_id}' is not present on the active turn of campaign '{campaign_id}'."
            )
        if character_id == campaign.character_id:
            raise LeafCharacterRemovalForbiddenError(
                "The campaign's primary character cannot be removed."
            )
        if leaf_turn.actor_id == character_id:
            raise LeafCharacterRemovalForbiddenError(
                "Cannot remove the character who spoke on the active turn."
            )
        if st.join_meta is None or st.join_meta.joined_at_turn_id != leaf_turn.id:
            raise LeafCharacterRemovalForbiddenError(
                "Only characters added on the current leaf turn can be removed."
            )

        reconciled_parties: list[PartyRecord] = []
        parties_changed = False
        solo_plan_transfers: dict[str, MovementPlan] = {}
        name_map = self._load_character_names(list(leaf_turn.character_states.keys()))
        for party in leaf_turn.world_snapshot.parties or ():
            if character_id not in party.member_ids:
                reconciled_parties.append(party)
                continue
            parties_changed = True
            remaining = [mid for mid in party.member_ids if mid != character_id]
            if USER_PARTY_MEMBER_ID in remaining:
                if len(remaining) >= 2:
                    reconciled_parties.append(
                        party.model_copy(
                            update={
                                "member_ids": remaining,
                                "leader_id": USER_PARTY_MEMBER_ID,
                            }
                        )
                    )
            else:
                if len(remaining) >= 2:
                    next_leader = elect_party_leader(
                        remaining, current_leader_id=party.leader_id
                    )
                    reconciled_parties.append(
                        party.model_copy(
                            update={
                                "member_ids": remaining,
                                "leader_id": next_leader,
                                "name": default_party_name(remaining, name_map),
                            }
                        )
                    )
                elif len(remaining) == 1 and party.movement_plan is not None:
                    sole_id = remaining[0]
                    sole_st = leaf_turn.character_states.get(sole_id)
                    if sole_st is not None and sole_st.movement_plan is None:
                        solo_plan_transfers[sole_id] = party.movement_plan

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "DELETE FROM character_states WHERE turn_id = ? AND character_id = ?",
                (leaf_turn.id, character_id),
            )
            if parties_changed:
                conn.execute(
                    "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
                    (
                        json.dumps([p.model_dump() for p in reconciled_parties]),
                        leaf_turn.id,
                    ),
                )
            for sole_id, transferred_plan in solo_plan_transfers.items():
                conn.execute(
                    "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                    (_dump_movement_plan_json(transferred_plan), leaf_turn.id, sole_id),
                )

            still_in_campaign = conn.execute(
                """
                SELECT 1 FROM character_states cs
                JOIN turn_nodes t ON t.id = cs.turn_id
                WHERE t.campaign_id = ? AND cs.character_id = ?
                LIMIT 1
                """,
                (campaign_id, character_id),
            ).fetchone()
            if not still_in_campaign:
                conn.execute(
                    "DELETE FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
                    (campaign_id, character_id),
                )
                conn.execute(
                    "DELETE FROM campaign_character_memories WHERE campaign_id = ? AND character_id = ?",
                    (campaign_id, character_id),
                )
                conn.execute(
                    """
                    DELETE FROM vector_entries
                    WHERE campaign_id = ? AND source_type = 'character_shard' AND character_id = ?
                    """,
                    (campaign_id, character_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def list_campaigns(self, owner_id: str | None = None) -> list[CampaignRecord]:
        conn = self._connect()
        try:
            if owner_id is not None:
                rows = conn.execute(
                    "SELECT id FROM campaigns WHERE owner_id = ? ORDER BY created_at DESC, rowid DESC",
                    (owner_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT id FROM campaigns ORDER BY created_at DESC, rowid DESC").fetchall()
        finally:
            conn.close()
        return [self.get_campaign(r["id"]) for r in rows]

    def get_campaign(
        self, campaign_id: str, owner_id: str | None = None
    ) -> CampaignRecord:
        conn = self._connect()
        try:
            if owner_id is not None:
                r = conn.execute(
                    """
                    SELECT c.*,
                           w.name AS joined_world_name,
                           ch.name AS joined_character_name,
                           ch.portraits_json AS joined_character_portraits_json
                    FROM campaigns c
                    LEFT JOIN worlds w ON w.id = c.world_id
                    LEFT JOIN characters ch ON ch.id = c.character_id
                    WHERE c.id = ? AND c.owner_id = ?
                    """,
                    (campaign_id, owner_id),
                ).fetchone()
            else:
                r = conn.execute(
                    """
                    SELECT c.*,
                           w.name AS joined_world_name,
                           ch.name AS joined_character_name,
                           ch.portraits_json AS joined_character_portraits_json
                    FROM campaigns c
                    LEFT JOIN worlds w ON w.id = c.world_id
                    LEFT JOIN characters ch ON ch.id = c.character_id
                    WHERE c.id = ?
                    """,
                    (campaign_id,),
                ).fetchone()
            if not r:
                raise KeyError(f"Campaign '{campaign_id}' not found")
            cc_rows = conn.execute(
                "SELECT character_id FROM campaign_characters WHERE campaign_id = ? ORDER BY created_at ASC",
                (campaign_id,),
            ).fetchall()
            participant_ids = [row["character_id"] for row in cc_rows]
            if r["character_id"] not in participant_ids:
                participant_ids.insert(0, r["character_id"])
            preset_id = r["prompt_preset_id"] if "prompt_preset_id" in r.keys() else None
            persona_id = r["persona_id"] if "persona_id" in r.keys() else None
            persona_snapshot = None
            if "persona_snapshot_json" in r.keys() and r["persona_snapshot_json"]:
                try:
                    persona_snapshot = PersonaRecord.model_validate_json(r["persona_snapshot_json"])
                except Exception:
                    pass
            if persona_snapshot is not None:
                persona_snapshot = self._hydrate_persona_records_conn(conn, [persona_snapshot])[0]
            if persona_snapshot is None:
                default_p = get_default_persona(owner_id=r["owner_id"] if "owner_id" in r.keys() and r["owner_id"] else "default_user")
                persona_snapshot = default_p
                if not persona_id:
                    persona_id = default_p.id
            world_settings = CampaignWorldSettings()
            needs_voice_inference = True
            if "world_settings_json" in r.keys() and r["world_settings_json"]:
                try:
                    raw_ws = json.loads(r["world_settings_json"])
                    if isinstance(raw_ws, dict) and raw_ws.get("narrative_voice") in (
                        "first_person",
                        "storyteller",
                    ):
                        needs_voice_inference = False
                    world_settings = CampaignWorldSettings.model_validate(raw_ws)
                except Exception:
                    pass
            if needs_voice_inference:
                inferred_voice: NarrativeVoice = "first_person"
                if len(participant_ids) > 1:
                    inferred_voice = "storyteller"
                else:
                    turn0_row = conn.execute(
                        "SELECT actor_id FROM turn_nodes WHERE campaign_id = ? AND depth_index = 0 LIMIT 1",
                        (campaign_id,),
                    ).fetchone()
                    if turn0_row and turn0_row["actor_id"] == "__narrator__":
                        inferred_voice = "storyteller"
                world_settings = world_settings.model_copy(
                    update={"narrative_voice": inferred_voice}
                )
            joined_portrait_url: str | None = None
            raw_portraits_json = (
                r["joined_character_portraits_json"]
                if "joined_character_portraits_json" in r.keys()
                else None
            )
            if raw_portraits_json:
                try:
                    parsed_portraits = json.loads(raw_portraits_json)
                    if isinstance(parsed_portraits, dict):
                        neutral_url = parsed_portraits.get("neutral")
                        if isinstance(neutral_url, str) and neutral_url.strip():
                            joined_portrait_url = neutral_url.strip()
                        else:
                            for val in parsed_portraits.values():
                                if isinstance(val, str) and val.strip():
                                    joined_portrait_url = val.strip()
                                    break
                except Exception:
                    pass
            return CampaignRecord(
                id=r["id"],
                name=r["name"],
                world_id=r["world_id"],
                character_id=r["character_id"],
                world_name=r["joined_world_name"] if "joined_world_name" in r.keys() else None,
                character_name=r["joined_character_name"] if "joined_character_name" in r.keys() else None,
                character_portrait_url=joined_portrait_url,
                persona_id=persona_id,
                persona_snapshot=persona_snapshot,
                participant_character_ids=participant_ids,
                active_leaf_turn_id=r["active_leaf_turn_id"],
                prompt_preset_id=preset_id,
                world_settings=world_settings,
                created_at=r["created_at"],
            )
        finally:
            conn.close()

    def set_campaign_prompt_preset(
        self,
        campaign_id: str,
        prompt_preset_id: str | None,
        owner_id: str | None = None,
    ) -> CampaignRecord:
        """Assign or clear an active prompt preset on a specific campaign."""
        conn = self._connect()
        try:
            if owner_id is not None:
                r = conn.execute(
                    "SELECT id FROM campaigns WHERE id = ? AND owner_id = ?",
                    (campaign_id, owner_id),
                ).fetchone()
            else:
                r = conn.execute("SELECT id FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if not r:
                raise KeyError(f"Campaign '{campaign_id}' not found")
            conn.execute(
                "UPDATE campaigns SET prompt_preset_id = ? WHERE id = ?",
                (prompt_preset_id, campaign_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_campaign(campaign_id, owner_id=owner_id)

    def update_campaign_world_settings(
        self,
        campaign_id: str,
        world_settings: CampaignWorldSettings,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Update per-campaign world settings forward-only without touching the base world."""
        self.get_campaign(campaign_id, owner_id=owner_id)
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE campaigns SET world_settings_json = ? WHERE id = ?",
                (world_settings.model_dump_json(), campaign_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def delete_campaign(
        self, campaign_id: str, owner_id: str | None = None
    ) -> None:
        """Delete a campaign, its entire turn tree, episodic vectors, and campaign-improvised locations."""
        conn = self._connect()
        try:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT id FROM campaigns WHERE id = ? AND owner_id = ?",
                    (campaign_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id FROM campaigns WHERE id = ?", (campaign_id,)
                ).fetchone()
            if not row:
                raise KeyError(f"Campaign '{campaign_id}' not found")

            _delete_campaign_rows(conn, campaign_id)
            conn.commit()
        finally:
            conn.close()
