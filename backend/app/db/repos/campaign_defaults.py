"""Initial campaign defaults, persona resolution, party normalization, and Turn-0 prose helpers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from app.db.repos.campaign_routine_helpers import build_joined_character_default_routine_plan
from app.engine.affective_engine import seed_initial_care_state
from app.schemas.character import CharacterObjective, CharacterRecord, CharacterStateSnapshot
from app.schemas.party import MovementPlan, StartingNpcPartySpec, USER_PARTY_MEMBER_ID
from app.schemas.persona import PersonaRecord, get_default_persona
from app.schemas.turn import CampaignWorldSettings, NarrativeVoice
from app.schemas.world import LocationNode, WorldGlobalRules, WorldRecord


def build_initial_campaign_world_settings(
    rules: WorldGlobalRules,
    narrative_voice: NarrativeVoice,
) -> CampaignWorldSettings:
    """Build initial per-campaign world settings copied from WorldGlobalRules defaults."""
    return CampaignWorldSettings(
        describe_on_first_visit=getattr(rules, "describe_on_first_visit", True),
        auto_spawn_props_on_search_crit=getattr(
            rules, "auto_spawn_props_on_search_crit", False
        ),
        auto_extract_party_routines=getattr(
            rules, "auto_extract_party_routines", False
        ),
        auto_extract_appointments=getattr(
            rules, "auto_extract_appointments", False
        ),
        remote_comms_enabled=getattr(rules, "remote_comms_enabled", True),
        remote_comms_medium=str(getattr(rules, "remote_comms_medium", "") or "").strip()[:60],
        narrative_voice=narrative_voice,
        prose_auto_guidance_enabled=True,
        prose_auto_sensitivity="gentle",
    )


def resolve_campaign_persona_for_create(
    repo: Any,
    *,
    persona_id: str | None,
    owner_id: str | None,
) -> tuple[PersonaRecord | None, str | None, str | None]:
    """Resolve initial persona, persona_id, and serialized persona_snapshot_json for campaign creation."""
    persona: PersonaRecord | None = None
    eff_persona_id = persona_id
    if eff_persona_id:
        persona = repo.get_persona(eff_persona_id, owner_id=owner_id)
    if not persona:
        if owner_id:
            persona = repo.ensure_default_persona_for_user(owner_id)
            eff_persona_id = persona.id
        else:
            conn = repo._connect()
            try:
                first_user = conn.execute(
                    "SELECT id FROM users ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
            finally:
                conn.close()
            if first_user:
                persona = repo.ensure_default_persona_for_user(first_user["id"])
                eff_persona_id = persona.id
            else:
                persona = get_default_persona(owner_id="default_user")
                eff_persona_id = None
    persona_snapshot_json = persona.model_dump_json() if persona else None
    return persona, eff_persona_id, persona_snapshot_json


def normalize_starting_parties_for_create(
    *,
    all_char_ids: Sequence[str],
    valid_loc_ids: set[str],
    player_loc_id: str,
    loc_map: dict[str, str],
    start_in_party_character_ids: list[str] | None,
    starting_npc_parties: Sequence[StartingNpcPartySpec] | None,
) -> tuple[list[str], list[StartingNpcPartySpec], set[str]]:
    """Normalize player starting party IDs and NPC starting parties, updating loc_map."""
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
    return valid_start_party_ids, normalized_npc_parties, assigned_npc_members


def build_turn0_opening_prose(
    *,
    opening_prose: str | None,
    effective_start_focus: str,
    primary_loc: LocationNode,
    world: WorldRecord,
    character: CharacterRecord | None,
) -> tuple[str, bool]:
    """Resolve Turn-0 opening prose and whether to skip the first-visit location card."""
    has_custom_opening = bool(opening_prose and opening_prose.strip())
    if has_custom_opening:
        root_prose = (opening_prose or "").strip()
    elif effective_start_focus == "world" or character is None:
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

    char_init_msg = (character.initial_message or "").strip() if character is not None else ""
    skip_turn_0_location_card = (not has_custom_opening) and (
        "{location_description}" in char_init_msg or not char_init_msg
    )
    return root_prose, skip_turn_0_location_card


def merge_bundled_cast_for_campaign_create(
    *,
    bundled_cast: Sequence[CharacterRecord],
    all_char_ids: list[str],
    characters_by_id: dict[str, CharacterRecord],
    loc_map: dict[str, str],
    valid_loc_ids: set[str],
    player_loc_id: str,
    world: WorldRecord,
    assigned_party_members: set[str],
    solo_routine_plans: dict[str, MovementPlan],
) -> None:
    """Auto-enroll world-bundled cast members using authored starting locations and default routines."""
    for bc in bundled_cast:
        if bc.id not in all_char_ids:
            all_char_ids.append(bc.id)
        if bc.id not in characters_by_id:
            characters_by_id[bc.id] = bc
        if bc.id not in loc_map:
            default_loc = (
                bc.default_starting_location_id
                if bc.default_starting_location_id in valid_loc_ids
                else player_loc_id
            )
            loc_map[bc.id] = default_loc
        if (
            bc.id not in assigned_party_members
            and bc.id not in solo_routine_plans
            and bc.default_routine is not None
        ):
            plan = build_joined_character_default_routine_plan(
                char=bc,
                campaign_world_id=world.id,
                world=world,
                target_loc_id=loc_map.get(bc.id, player_loc_id),
                active_loc_id=player_loc_id,
                world_timestamp=world.global_rules.starting_timestamp,
            )
            if plan is not None:
                solo_routine_plans[bc.id] = plan


def build_turn0_character_state(
    *,
    turn_id: str,
    char: CharacterRecord,
    location_id: str,
    movement_plan: MovementPlan | None,
    seed_objective_fn: Callable[[CharacterRecord, int], CharacterObjective | None],
) -> CharacterStateSnapshot:
    """Construct the initial Turn-0 CharacterStateSnapshot for a participant character."""
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=char.id,
        current_location_id=location_id,
        mood_label=char.baseline_psyche.mood_label,
        valence=char.baseline_psyche.valence,
        arousal=char.baseline_psyche.arousal,
        active_want=char.baseline_psyche.default_want,
        active_plan=char.baseline_psyche.default_plan,
        arc_objective=seed_objective_fn(char, 0),
        relationship_notes={"user": "Acquaintance / Uncertain trust"},
        equipped=list(char.equipped),
        inventory=list(char.inventory),
        care_state=seed_initial_care_state(
            char.baseline_psyche,
            initial_elapsed_minutes=0,
        ),
        movement_plan=movement_plan,
    )
