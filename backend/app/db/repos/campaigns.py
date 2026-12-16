"""Campaign creation, membership, and prompt preset assignment."""

from __future__ import annotations

import json
from typing import Any
import uuid
from collections.abc import Sequence

from app.engine.affective_engine import seed_initial_care_state
from app.engine.parties import default_party_name
from app.schemas.character import (
    CharacterJoinEntryMode,
    CharacterObjective,
)
from app.schemas.party import (
    MovementPlan,
    PartyRecord,
    StartingNpcPartySpec,
    StartingRoutineSpec,
)
from app.db.repos.campaign_defaults import (
    build_initial_campaign_world_settings,
    build_turn0_campaign_states,
    build_turn0_cognition_and_speakers,
    build_turn0_opening_prose,
    insert_campaign_with_persona_conn,
    merge_bundled_cast_for_campaign_create,
    normalize_starting_parties_for_create,
    resolve_campaign_persona_for_create,
    resolve_campaign_world_settings_and_portrait,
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
from app.db.repos.campaign_bundled_helpers import (
    apply_character_retirement_conn,
    build_join_metadata_for_add,
    cleanup_unreferenced_removed_character_conn,
    persist_joined_character_conn,
    reconcile_leaf_met_character_ids_on_undo_conn,
    reconcile_parties_on_character_removal,
)
from app.db.repos.campaign_routine_helpers import (
    build_campaign_starting_routine_plans,
    build_joined_character_default_routine_plan,
)
from app.db.repos.base import (
    ActivePovRemovalForbiddenError,
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    PersonaRemovalForbiddenError,
    _delete_campaign_rows,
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
    non_arrival = [t for t in suffix if t.actor_id not in ("__arrival__", "__fast_travel__")]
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
        character_id: str | None = None,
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
        include_world_cast: bool = True,
        selected_library_count: int | None = None,
        initial_pov_character_id: str | None = None,
    ) -> CampaignRecord:
        """Create a new campaign and initialize Turn 0 (opening scene snapshot)."""
        camp_id = campaign_id or f"camp_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        world = self.get_world(world_id, base_only=True, owner_id=owner_id)
        if world.pending_deletion:
            raise ValueError(
                f"World '{world_id}' is archived or deleted and cannot be used to start a new campaign."
            )
        character = self.get_character(character_id, owner_id=owner_id) if character_id else None
        if character is not None and character.pending_deletion:
            raise ValueError(
                f"Character '{character_id}' is archived or deleted and cannot be used to start a new campaign."
            )

        clean_initial_pov = (initial_pov_character_id or "").strip() or None
        is_character_start = bool(
            clean_initial_pov is not None and not (persona_id or "").strip()
        )
        if is_character_start:
            persona, persona_id, persona_snapshot_json = None, None, None
        else:
            persona, persona_id, persona_snapshot_json = resolve_campaign_persona_for_create(
                self, persona_id=persona_id, owner_id=owner_id
            )

        all_char_ids: list[str] = [character.id] if character is not None else []
        for cid in character_ids or []:
            if cid not in all_char_ids:
                all_char_ids.append(cid)

        bundled_cast = self.list_world_cast(world_id, owner_id=owner_id) if include_world_cast else []
        if not all_char_ids and not bundled_cast:
            raise ValueError("At least one character or world-bundled cast member is required.")

        extra_characters = [
            self.get_character(cid, owner_id=owner_id)
            for cid in all_char_ids
            if character is None or cid != character.id
        ]
        for extra_char in extra_characters:
            if extra_char.pending_deletion:
                raise ValueError(
                    f"Character '{extra_char.id}' is archived or deleted and cannot be used to start a new campaign."
                )

        characters_by_id = {
            **({character.id: character} if character is not None else {}),
            **{ec.id: ec for ec in extra_characters},
        }
        eff_selected_library_count = (
            selected_library_count
            if selected_library_count is not None
            else sum(1 for c in characters_by_id.values() if c.character_scope != "world_bundled")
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
            if cid in all_char_ids or any(bc.id == cid for bc in bundled_cast)
        }
        for cid, lid in loc_map.items():
            if lid not in valid_loc_ids:
                raise ValueError(
                    f"Unknown starting location '{lid}' for character '{cid}'."
                )
        for bc in bundled_cast:
            if bc.id not in all_char_ids:
                all_char_ids.append(bc.id)
            if bc.id not in characters_by_id:
                characters_by_id[bc.id] = bc
            if bc.id not in loc_map:
                loc_map[bc.id] = (
                    bc.default_starting_location_id
                    if bc.default_starting_location_id in valid_loc_ids
                    else player_loc_id
                )
        if clean_initial_pov is not None:
            if clean_initial_pov not in all_char_ids:
                raise ValueError(
                    f"Initial POV character '{clean_initial_pov}' must belong to the campaign cast."
                )
            player_loc_id = loc_map.get(clean_initial_pov, player_loc_id)
            loc_map[clean_initial_pov] = player_loc_id
        other_characters = [
            characters_by_id[cid]
            for cid in all_char_ids
            if character is None or cid != character.id
        ]

        valid_start_party_ids, normalized_npc_parties, assigned_npc_members = (
            normalize_starting_parties_for_create(
                all_char_ids=all_char_ids,
                valid_loc_ids=valid_loc_ids,
                player_loc_id=player_loc_id,
                loc_map=loc_map,
                start_in_party_character_ids=start_in_party_character_ids,
                starting_npc_parties=starting_npc_parties,
                active_pov_actor_id=clean_initial_pov,
            )
        )

        primary_char_loc_id = loc_map.get(character.id, player_loc_id) if character is not None else player_loc_id

        starting_party_plans, solo_routine_plans = build_campaign_starting_routine_plans(
            world=world,
            player_loc_id=player_loc_id,
            loc_map=loc_map,
            all_char_ids=all_char_ids,
            assigned_party_members=assigned_npc_members,
            normalized_npc_parties=normalized_npc_parties,
            character_routines=character_routines,
            characters_by_id=characters_by_id,
        )
        if bundled_cast:
            merge_bundled_cast_for_campaign_create(
                bundled_cast=bundled_cast,
                all_char_ids=all_char_ids,
                characters_by_id=characters_by_id,
                loc_map=loc_map,
                valid_loc_ids=valid_loc_ids,
                player_loc_id=player_loc_id,
                world=world,
                assigned_party_members=assigned_npc_members,
                solo_routine_plans=solo_routine_plans,
            )

        self_controlled_primary = bool(
            clean_initial_pov is not None
            and character is not None
            and character.id == clean_initial_pov
        )
        effective_actor_id = actor_id or (
            "__narrator__"
            if (character is None or self_controlled_primary)
            else character.id
        )
        effective_start_focus = (
            "world"
            if (character is None or self_controlled_primary)
            else (start_focus or ("world" if effective_actor_id == "__narrator__" else "character"))
        )
        if (
            effective_start_focus == "character"
            and character is not None
            and primary_char_loc_id != player_loc_id
        ):
            raise ValueError(
                "Character Greeting requires the focused character to start in the same location as the player."
            )
        effective_narrative_voice: NarrativeVoice = (
            "storyteller"
            if character is None
            else (
                narrative_voice
                or resolve_default_narrative_voice(
                    eff_selected_library_count, effective_start_focus
                )
            )
        )
        camp_world_settings = build_initial_campaign_world_settings(
            world.global_rules, effective_narrative_voice
        )

        eff_persona = (
            None
            if is_character_start
            else (persona or get_default_persona(owner_id=owner_id or "default_user"))
        )
        conn = self._connect()
        try:
            persona_char = insert_campaign_with_persona_conn(
                conn,
                campaign_id=camp_id,
                owner_id=owner_id,
                name=name,
                world_id=world_id,
                character_id=character_id,
                persona=eff_persona,
                persona_id=persona_id,
                persona_snapshot_json=persona_snapshot_json,
                prompt_preset_id=prompt_preset_id,
                world_settings_json=camp_world_settings.model_dump_json(),
                all_char_ids=all_char_ids,
                now=now,
                initial_pov_character_id=clean_initial_pov,
            )
            conn.commit()
        finally:
            conn.close()
        eff_pov_actor_id = clean_initial_pov or (
            persona_char.id if persona_char is not None else ""
        )

        # Seed root turn (Turn 0) so every branch has a root state snapshot
        primary_loc = self.get_location(player_loc_id)
        root_prose, skip_turn_0_location_card = build_turn0_opening_prose(
            opening_prose=opening_prose,
            effective_start_focus=effective_start_focus,
            primary_loc=primary_loc,
            world=world,
            character=character,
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

        char_name_map = {cid: char_obj.name for cid, char_obj in characters_by_id.items()}
        root_turn_id = f"turn_{uuid.uuid4().hex[:10]}"
        root_parties: list[PartyRecord] = (
            [
                PartyRecord(
                    id=f"party_{uuid.uuid4().hex[:8]}",
                    name="Your Party",
                    member_ids=[eff_pov_actor_id, *valid_start_party_ids],
                    leader_id=eff_pov_actor_id,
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
        root_char_state, all_extra_states, met_at_start = build_turn0_campaign_states(
            root_turn_id=root_turn_id,
            world=world,
            persona_char=persona_char,
            player_loc_id=player_loc_id,
            primary_char_loc_id=primary_char_loc_id,
            character=character,
            other_characters=other_characters,
            loc_map=loc_map,
            root_visited_ids=root_visited_ids,
            root_visited_container_ids=root_visited_container_ids,
            root_parties=root_parties,
            solo_routine_plans=solo_routine_plans,
            seed_objective_fn=_seed_objective_at_depth,
            active_pov_actor_id=eff_pov_actor_id,
        )
        extra_states = [
            s
            for s in all_extra_states
            if persona_char is None or s.character_id != persona_char.id
        ]
        root_snapshot = WorldStateSnapshot(
            turn_id=root_turn_id,
            world_timestamp=world.global_rules.starting_timestamp,
            active_location_id=player_loc_id,
            scene_flags=["Scene Opening"],
            campaign_elapsed_minutes=0,
            visited_location_ids=root_visited_ids,
            visited_container_ids=root_visited_container_ids,
            parties=root_parties,
            met_character_ids=met_at_start,
        )

        root_cognition, root_cognitions, active_speaker_id, speaker_list = (
            build_turn0_cognition_and_speakers(
                skip_turn_0_cognition=skip_turn_0_cognition,
                primary_loc_name=primary_loc.name,
                player_loc_id=player_loc_id,
                primary_char_loc_id=primary_char_loc_id,
                character=character,
                other_characters=other_characters,
                extra_states=extra_states,
                loc_map=loc_map,
                characters_by_id=characters_by_id,
                eff_pov_actor_id=eff_pov_actor_id,
                effective_actor_id=effective_actor_id,
            )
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
            cognition_character_names=char_name_map,
            pre_turn=PreTurnAnalysis(
                active_speaker_id=active_speaker_id,
                speaker_order=speaker_list,
            ),
            world_snapshot=root_snapshot,
            character_state=root_char_state,
            extra_character_states=all_extra_states,
            pov_actor_id=eff_pov_actor_id,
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
        if not is_character_start and persona:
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
        apply_default_routine: bool = False,
        suppress_arrival_cue: bool = False,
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
                raise ValueError("Off-screen movement plans cannot be assigned when placing a character in the current room.")
            built_plan = self._validate_and_build_movement_plan_from_spec(
                world=world, leaf_turn=leaf_turn, unlock_lore=unlock_lore, unit_location_id=target_loc_id, spec=movement_plan_spec, owner_id=char.id,
            )
        elif apply_default_routine:
            built_plan = build_joined_character_default_routine_plan(
                char=char, campaign_world_id=campaign.world_id, world=world, target_loc_id=target_loc_id, active_loc_id=active_loc_id, world_timestamp=leaf_turn.world_snapshot.world_timestamp,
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

        witness_tid, witness_depth = (
            compute_continuous_stay_start(branch_turns, target_loc_id)
            if entry_mode == "present_for_stay"
            else (None, None)
        )
        join_meta = build_join_metadata_for_add(
            leaf_turn_id=leaf_turn.id,
            leaf_depth=leaf_turn.depth_index,
            target_loc_id=target_loc_id,
            active_loc_id=active_loc_id,
            entry_mode=entry_mode,
            suppress_arrival_cue=suppress_arrival_cue,
            witness_tid=witness_tid,
            witness_depth=witness_depth,
        )

        joined_care = seed_initial_care_state(
            char.baseline_psyche,
            initial_elapsed_minutes=leaf_turn.world_snapshot.campaign_elapsed_minutes,
        )
        now = utc_now_iso()
        conn = self._connect()
        try:
            persist_joined_character_conn(
                conn,
                campaign_id=campaign_id,
                leaf_turn=leaf_turn,
                world=world,
                char=char,
                target_loc_id=target_loc_id,
                active_loc_id=active_loc_id,
                resolved_want=resolved_want,
                resolved_plan=resolved_plan,
                joined_care=joined_care,
                joined_objective=joined_objective,
                built_plan=built_plan,
                join_meta=join_meta,
                persona_character_id=campaign.persona_character_id,
                active_pov_actor_id=campaign.active_pov_actor_id,
                now=now,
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

        if campaign.active_pov_actor_id and character_id == campaign.active_pov_actor_id:
            raise ActivePovRemovalForbiddenError(
                "Cannot remove the active POV character. Switch viewpoints first."
            )
        if campaign.persona_character_id and character_id == campaign.persona_character_id:
            raise PersonaRemovalForbiddenError(
                "Cannot remove the campaign's bound player persona character."
            )

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(
                f"Character '{character_id}' is not present on the active turn of campaign '{campaign_id}'."
            )
        if campaign.character_id is not None and character_id == campaign.character_id:
            raise LeafCharacterRemovalForbiddenError(
                "The campaign's primary character cannot be removed."
            )
        if leaf_turn.actor_id == character_id or leaf_turn.pov_actor_id == character_id:
            raise LeafCharacterRemovalForbiddenError(
                "Cannot remove the character who spoke or authored the active turn."
            )
        conn_check = self._connect()
        try:
            pov_hist = conn_check.execute(
                "SELECT 1 FROM turn_nodes WHERE campaign_id = ? AND pov_actor_id = ? LIMIT 1",
                (campaign_id, character_id),
            ).fetchone()
        finally:
            conn_check.close()
        if pov_hist is not None:
            return self.retire_campaign_character(
                campaign_id, character_id, owner_id=owner_id
            )
        if st.join_meta is None or st.join_meta.joined_at_turn_id != leaf_turn.id:
            raise LeafCharacterRemovalForbiddenError(
                "Only characters added on the current leaf turn can be removed."
            )

        name_map = self._load_character_names(list(leaf_turn.character_states.keys()))
        reconciled_parties, parties_changed, solo_plan_transfers = (
            reconcile_parties_on_character_removal(
                character_id=character_id,
                leaf_turn=leaf_turn,
                name_map=name_map,
                persona_character_id=campaign.persona_character_id,
                active_pov_actor_id=campaign.active_pov_actor_id,
            )
        )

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

            reconcile_leaf_met_character_ids_on_undo_conn(
                conn, leaf_turn.id, leaf_turn.parent_turn_id, character_id
            )
            cleanup_unreferenced_removed_character_conn(conn, self, campaign_id, character_id)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def retire_campaign_character(
        self,
        campaign_id: str,
        character_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Soft-retire a campaign participant without corrupting historical turn POV authorship."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no active leaf turn")
        if campaign.active_pov_actor_id and character_id == campaign.active_pov_actor_id:
            raise ActivePovRemovalForbiddenError(
                "Cannot retire the active POV character. Switch viewpoints first."
            )
        if campaign.persona_character_id and character_id == campaign.persona_character_id:
            raise PersonaRemovalForbiddenError(
                "Cannot retire the campaign's bound player persona character."
            )

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        if character_id not in leaf_turn.character_states and character_id not in campaign.participant_character_ids:
            raise KeyError(
                f"Character '{character_id}' is not an active participant of campaign '{campaign_id}'."
            )

        name_map = self._load_character_names(list(leaf_turn.character_states.keys()))
        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            apply_character_retirement_conn(
                conn,
                campaign_id=campaign_id,
                character_id=character_id,
                leaf_turn=leaf_turn,
                name_map=name_map,
                now=now,
                persona_character_id=campaign.persona_character_id,
                active_pov_actor_id=campaign.active_pov_actor_id,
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
                """
                SELECT cc.character_id
                FROM campaign_characters cc
                LEFT JOIN characters ch ON ch.id = cc.character_id
                WHERE cc.campaign_id = ?
                  AND COALESCE(cc.is_retired, 0) = 0
                  AND COALESCE(ch.character_scope, 'library') != 'campaign_persona'
                ORDER BY cc.created_at ASC
                """,
                (campaign_id,),
            ).fetchall()
            participant_ids = [row["character_id"] for row in cc_rows]
            retired_primary = bool(
                r["character_id"]
                and conn.execute(
                    "SELECT 1 FROM campaign_characters WHERE campaign_id = ? AND character_id = ? AND COALESCE(is_retired, 0) = 1",
                    (campaign_id, r["character_id"]),
                ).fetchone()
            )
            if r["character_id"] and not retired_primary and r["character_id"] not in participant_ids:
                participant_ids.insert(0, r["character_id"])
            preset_id = r["prompt_preset_id"] if "prompt_preset_id" in r.keys() else None
            persona_id = r["persona_id"] if "persona_id" in r.keys() else None
            persona_character_id = (
                r["persona_character_id"]
                if "persona_character_id" in r.keys()
                else None
            )
            active_pov_actor_id = (
                r["active_pov_actor_id"]
                if "active_pov_actor_id" in r.keys()
                else None
            )
            persona_snapshot = None
            if "persona_snapshot_json" in r.keys() and r["persona_snapshot_json"]:
                try:
                    persona_snapshot = PersonaRecord.model_validate_json(r["persona_snapshot_json"])
                except Exception:
                    pass
            if persona_snapshot is not None:
                persona_snapshot = self._hydrate_persona_records_conn(conn, [persona_snapshot])[0]
            is_char_start_campaign = (
                persona_snapshot is None
                and not persona_id
                and not persona_character_id
                and bool(active_pov_actor_id)
            )
            if persona_snapshot is None and not is_char_start_campaign:
                default_p = get_default_persona(owner_id=r["owner_id"] if "owner_id" in r.keys() and r["owner_id"] else "default_user")
                persona_snapshot = default_p
                if not persona_id:
                    persona_id = default_p.id
            world_settings, joined_portrait_url = resolve_campaign_world_settings_and_portrait(
                conn,
                campaign_id=campaign_id,
                raw_world_settings_json=(
                    r["world_settings_json"] if "world_settings_json" in r.keys() else None
                ),
                raw_portraits_json=(
                    r["joined_character_portraits_json"]
                    if "joined_character_portraits_json" in r.keys()
                    else None
                ),
                participant_count=len(participant_ids),
            )
            return CampaignRecord(
                id=r["id"],
                name=r["name"],
                world_id=r["world_id"],
                character_id=r["character_id"],
                world_name=r["joined_world_name"] if "joined_world_name" in r.keys() else None,
                character_name=r["joined_character_name"] if "joined_character_name" in r.keys() else None,
                character_portrait_url=joined_portrait_url,
                persona_id=persona_id,
                persona_character_id=persona_character_id,
                active_pov_actor_id=active_pov_actor_id,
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

            deleted_origin_ids = _delete_campaign_rows(conn, campaign_id)
            conn.commit()
            for oc_id in deleted_origin_ids:
                self._delete_character_media(oc_id)
        finally:
            conn.close()
