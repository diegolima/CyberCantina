"""Initial campaign defaults, persona resolution, party normalization, and Turn-0 prose helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Any
import uuid

from app.db.repos.campaign_routine_helpers import build_joined_character_default_routine_plan
from app.db.repos.character_clone_helpers import (
    insert_character_row_conn,
    parse_character_row_record,
)
from app.db.repos.fog_of_war import seed_character_discovered_state
from app.engine.affective_engine import seed_initial_care_state
from app.schemas.actor_identity import is_legacy_player_sentinel
from app.schemas.character import (
    BaselinePsyche,
    CharacterDiscoveredState,
    CharacterObjective,
    CharacterRecord,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    PersonaLoreEntry,
    coerce_item_list,
    dump_items_json,
)
from app.schemas.party import (
    CharacterDefaultRoutineSpec,
    MovementPlan,
    PartyRecord,
    StartingNpcPartySpec,
    USER_PARTY_MEMBER_ID,
)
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
    active_pov_actor_id: str | None = None,
) -> tuple[list[str], list[StartingNpcPartySpec], set[str]]:
    """Normalize player starting party IDs and NPC starting parties, updating loc_map."""
    clean_pov = (active_pov_actor_id or "").strip() or None
    valid_start_party_ids = [
        cid
        for cid in dict.fromkeys(start_in_party_character_ids or [])
        if cid in all_char_ids and cid != USER_PARTY_MEMBER_ID and cid != clean_pov
    ]
    for party_cid in valid_start_party_ids:
        loc_map[party_cid] = player_loc_id

    normalized_npc_parties: list[StartingNpcPartySpec] = []
    assigned_npc_members: set[str] = set(valid_start_party_ids)
    if clean_pov:
        assigned_npc_members.add(clean_pov)
    for spec in starting_npc_parties or []:
        if clean_pov and clean_pov in spec.member_ids:
            raise ValueError("Starting NPC parties cannot include the initial POV actor.")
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


def materialize_campaign_persona_character_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    owner_id: str | None,
    persona: PersonaRecord,
    now: str,
) -> CharacterRecord:
    """Materialize a campaign's bound player PersonaRecord into a campaign_persona Character row."""
    char_id = f"char_{uuid.uuid4().hex[:10]}"
    auto = persona.autonomous_profile
    core_persona = (
        (auto.core_persona.strip() if auto and auto.core_persona else "")
        or (persona.persona_bio or "").strip()
        or (persona.tagline or "").strip()
        or f"{persona.name} (player-controlled campaign persona)"
    )
    baseline_psyche = (
        auto.baseline_psyche
        if auto is not None and auto.baseline_psyche is not None
        else BaselinePsyche(
            mood_label="Composed",
            core_drive="Navigate what unfolds",
            core_fear="Being caught off guard",
            default_want="Assess the situation and decide how to proceed.",
            default_plan="Observe the surroundings and respond naturally.",
        )
    )
    equipped = coerce_item_list(persona.equipped, default_is_secret=False)
    inventory = coerce_item_list(persona.inventory, default_is_secret=True)
    lore_entries = [PersonaLoreEntry.model_validate(le) for le in persona.lore_entries]
    portraits = {"default": persona.portrait_url} if persona.portrait_url else {}
    draft = CharacterWizardDraft(
        name=persona.name,
        tagline=persona.tagline,
        species=persona.species or "Human",
        sex=persona.sex,
        pronouns=persona.pronouns,
        age=persona.age or "",
        age_is_secret=bool(persona.age_is_secret),
        character_bio=persona.persona_bio,
        build_and_height=persona.build_and_height,
        distinctive_features=list(persona.distinctive_features),
        core_persona=core_persona,
        communication_style=list(auto.communication_style) if auto else [],
        personality_traits=list(auto.personality_traits) if auto else [],
        moral_code=list(auto.moral_code) if auto else [],
        quirks_flaws=list(auto.quirks_flaws) if auto else [],
        equipped=equipped,
        inventory=inventory,
        lore_entries=lore_entries,
        tags=list(persona.tags),
        portraits=portraits,
        gallery=list(persona.gallery),
        unsupported_fields=dict(persona.unsupported_fields or {}),
        baseline_psyche=baseline_psyche,
    )
    insert_character_row_conn(
        conn,
        character_id=char_id,
        owner_id=owner_id,
        character_scope="campaign_persona",
        origin_campaign_id=campaign_id,
        world_id=None,
        default_loc_id=None,
        default_routine_json=None,
        draft=draft,
        equipped_json=dump_items_json(equipped),
        inventory_json=dump_items_json(inventory),
        clean_tags=list(persona.tags),
        address_aliases_json="[]",
        creator_str="",
        creator_notes_str="",
        portraits_json=json_dumps_dict(portraits),
        gallery_json=json_dumps_list([g.model_dump() for g in persona.gallery]),
        now=now,
    )
    row = conn.execute("SELECT * FROM characters WHERE id = ?", (char_id,)).fetchone()
    if row is None:
        raise RuntimeError(f"Failed to materialize campaign_persona character '{char_id}'.")
    return parse_character_row_record(row, [])


def json_dumps_dict(val: Mapping[str, Any]) -> str:
    import json

    return json.dumps(dict(val))


def json_dumps_list(val: Sequence[Any]) -> str:
    import json

    return json.dumps(list(val))


def build_turn0_persona_character_state(
    *,
    turn_id: str,
    persona_char: CharacterRecord,
    location_id: str,
    discovered_state: CharacterDiscoveredState,
) -> CharacterStateSnapshot:
    """Construct the initial Turn-0 CharacterStateSnapshot for the materialized campaign_persona."""
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=persona_char.id,
        current_location_id=location_id,
        mood_label=persona_char.baseline_psyche.mood_label,
        valence=persona_char.baseline_psyche.valence,
        arousal=persona_char.baseline_psyche.arousal,
        active_want=persona_char.baseline_psyche.default_want,
        active_plan=persona_char.baseline_psyche.default_plan,
        equipped=list(persona_char.equipped),
        inventory=list(persona_char.inventory),
        discovered_state=discovered_state,
        care_state=seed_initial_care_state(
            persona_char.baseline_psyche,
            initial_elapsed_minutes=0,
        ),
    )


def seed_turn0_character_discovered_states(
    *,
    world: WorldRecord,
    persona_char: CharacterRecord | None,
    player_loc_id: str,
    root_visited_ids: Sequence[str],
    root_visited_container_ids: Sequence[str],
    met_at_start: Sequence[str],
    npcs: Sequence[CharacterRecord],
    loc_map: Mapping[str, str],
    solo_routine_plans: Mapping[str, MovementPlan],
    parties: Sequence[PartyRecord],
    active_pov_actor_id: str | None = None,
) -> tuple[CharacterDiscoveredState | None, dict[str, CharacterDiscoveredState]]:
    """Seed deterministic Turn-0 fog-of-war discovery ledgers for POV actor and all NPCs."""
    eff_pov_id = (active_pov_actor_id or "").strip() or (
        persona_char.id if persona_char is not None else ""
    )
    persona_char_id = persona_char.id if persona_char is not None else None
    peer_locations: dict[str, str] = (
        {persona_char.id: player_loc_id} if persona_char is not None else {}
    )
    for npc in npcs:
        peer_locations[npc.id] = loc_map.get(npc.id, player_loc_id)

    persona_discovered: CharacterDiscoveredState | None = None
    if persona_char is not None:
        is_pov_p = persona_char.id == eff_pov_id
        persona_discovered = seed_character_discovered_state(
            character_id=persona_char.id,
            start_location_id=player_loc_id,
            world=world,
            equipped=persona_char.equipped,
            inventory=persona_char.inventory,
            peer_locations=peer_locations,
            parties=parties,
            persona_character_id=persona_char_id,
            is_active_pov=is_pov_p,
            world_visited_location_ids=root_visited_ids if is_pov_p else (),
            world_visited_container_ids=root_visited_container_ids if is_pov_p else (),
            world_met_character_ids=met_at_start if is_pov_p else (),
        )
    npc_discovered: dict[str, CharacterDiscoveredState] = {}
    for npc in npcs:
        default_routine: CharacterDefaultRoutineSpec | None = getattr(npc, "default_routine", None)
        is_pov_npc = npc.id == eff_pov_id
        npc_discovered[npc.id] = seed_character_discovered_state(
            character_id=npc.id,
            start_location_id=loc_map.get(npc.id, player_loc_id),
            world=world,
            equipped=npc.equipped,
            inventory=npc.inventory,
            movement_plan=None if is_pov_npc else solo_routine_plans.get(npc.id),
            default_routine=None if is_pov_npc else default_routine,
            peer_locations=peer_locations,
            parties=parties,
            persona_character_id=persona_char_id,
            is_active_pov=is_pov_npc,
            world_visited_location_ids=root_visited_ids if is_pov_npc else (),
            world_visited_container_ids=root_visited_container_ids if is_pov_npc else (),
            world_met_character_ids=met_at_start if is_pov_npc else (),
        )
    return persona_discovered, npc_discovered


def insert_campaign_with_persona_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    owner_id: str | None,
    name: str,
    world_id: str,
    character_id: str | None,
    persona: PersonaRecord | None,
    persona_id: str | None,
    persona_snapshot_json: str | None,
    prompt_preset_id: str | None,
    world_settings_json: str,
    all_char_ids: Sequence[str],
    now: str,
    initial_pov_character_id: str | None = None,
) -> CharacterRecord | None:
    """Insert campaign row, optionally materialize campaign_persona, bind POV IDs, and register cast."""
    conn.execute(
        """
        INSERT INTO campaigns (
            id, owner_id, name, world_id, character_id, persona_id,
            persona_character_id, active_pov_actor_id, persona_snapshot_json,
            active_leaf_turn_id, prompt_preset_id, world_settings_json, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL, ?, ?, ?)
        """,
        (
            campaign_id,
            owner_id,
            name,
            world_id,
            character_id,
            persona_id,
            persona_snapshot_json,
            prompt_preset_id,
            world_settings_json,
            now,
        ),
    )
    persona_char: CharacterRecord | None = None
    if persona is not None:
        persona_char = materialize_campaign_persona_character_conn(
            conn,
            campaign_id=campaign_id,
            owner_id=owner_id,
            persona=persona,
            now=now,
        )
    eff_active_pov = (
        (initial_pov_character_id or "").strip()
        or (persona_char.id if persona_char is not None else None)
    )
    conn.execute(
        "UPDATE campaigns SET persona_character_id = ?, active_pov_actor_id = ? WHERE id = ?",
        (persona_char.id if persona_char is not None else None, eff_active_pov, campaign_id),
    )
    for cid in all_char_ids:
        conn.execute(
            """
            INSERT OR IGNORE INTO campaign_characters (
                campaign_id, character_id, joined_at_turn_id, created_at
            )
            VALUES (?, ?, NULL, ?)
            """,
            (campaign_id, cid, now),
        )
    return persona_char


def resolve_campaign_world_settings_and_portrait(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    raw_world_settings_json: str | None,
    raw_portraits_json: str | None,
    participant_count: int,
) -> tuple[CampaignWorldSettings, str | None]:
    """Hydrate CampaignWorldSettings (inferring legacy voice) and primary character portrait URL."""
    import json

    world_settings = CampaignWorldSettings()
    needs_voice_inference = True
    if raw_world_settings_json:
        try:
            raw_ws = json.loads(raw_world_settings_json)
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
        if participant_count > 1:
            inferred_voice = "storyteller"
        else:
            turn0_row = conn.execute(
                "SELECT actor_id FROM turn_nodes WHERE campaign_id = ? AND depth_index = 0 LIMIT 1",
                (campaign_id,),
            ).fetchone()
            if turn0_row and turn0_row["actor_id"] == "__narrator__":
                inferred_voice = "storyteller"
        world_settings = world_settings.model_copy(update={"narrative_voice": inferred_voice})

    joined_portrait_url: str | None = None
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
    return world_settings, joined_portrait_url


def build_turn0_campaign_states(
    *,
    root_turn_id: str,
    world: WorldRecord,
    persona_char: CharacterRecord | None,
    player_loc_id: str,
    primary_char_loc_id: str,
    character: CharacterRecord | None,
    other_characters: Sequence[CharacterRecord],
    loc_map: Mapping[str, str],
    root_visited_ids: Sequence[str],
    root_visited_container_ids: Sequence[str],
    root_parties: Sequence[PartyRecord],
    solo_routine_plans: Mapping[str, MovementPlan],
    seed_objective_fn: Callable[[CharacterRecord, int], CharacterObjective | None],
    active_pov_actor_id: str | None = None,
) -> tuple[CharacterStateSnapshot | None, list[CharacterStateSnapshot], list[str]]:
    """Build Turn-0 persona & NPC CharacterStateSnapshots with seeded discovery ledgers."""
    eff_pov_id = (active_pov_actor_id or "").strip() or (
        persona_char.id if persona_char is not None else ""
    )
    met_at_start = list(
        dict.fromkeys(
            (
                [character.id]
                if character is not None
                and primary_char_loc_id == player_loc_id
                and character.id != eff_pov_id
                else []
            )
            + [
                ec.id
                for ec in other_characters
                if loc_map.get(ec.id, player_loc_id) == player_loc_id
                and ec.id != eff_pov_id
            ]
        )
    )
    all_npcs = ([character] if character is not None else []) + list(other_characters)
    full_loc_map = {
        **({character.id: primary_char_loc_id} if character is not None else {}),
        **{ec.id: loc_map.get(ec.id, player_loc_id) for ec in other_characters},
    }
    persona_discovered, npc_discovered = seed_turn0_character_discovered_states(
        world=world,
        persona_char=persona_char,
        player_loc_id=player_loc_id,
        root_visited_ids=root_visited_ids,
        root_visited_container_ids=root_visited_container_ids,
        met_at_start=met_at_start,
        npcs=all_npcs,
        loc_map=full_loc_map,
        solo_routine_plans=solo_routine_plans,
        parties=root_parties,
        active_pov_actor_id=eff_pov_id,
    )
    persona_char_state = (
        build_turn0_persona_character_state(
            turn_id=root_turn_id,
            persona_char=persona_char,
            location_id=player_loc_id,
            discovered_state=persona_discovered,
        )
        if persona_char is not None and persona_discovered is not None
        else None
    )
    target_for_npcs = eff_pov_id or None
    root_char_state = (
        build_turn0_character_state(
            turn_id=root_turn_id,
            char=character,
            location_id=primary_char_loc_id,
            movement_plan=None if character.id == eff_pov_id else solo_routine_plans.get(character.id),
            seed_objective_fn=seed_objective_fn,
            discovered_state=npc_discovered.get(character.id),
            persona_character_id=None if character.id == eff_pov_id else target_for_npcs,
            is_active_pov=(character.id == eff_pov_id),
        )
        if character is not None
        else None
    )
    extra_states = [
        build_turn0_character_state(
            turn_id=root_turn_id,
            char=extra_char,
            location_id=loc_map.get(extra_char.id, player_loc_id),
            movement_plan=None if extra_char.id == eff_pov_id else solo_routine_plans.get(extra_char.id),
            seed_objective_fn=seed_objective_fn,
            discovered_state=npc_discovered.get(extra_char.id),
            persona_character_id=None if extra_char.id == eff_pov_id else target_for_npcs,
            is_active_pov=(extra_char.id == eff_pov_id),
        )
        for extra_char in other_characters
    ]
    all_extra = ([persona_char_state] if persona_char_state is not None else []) + extra_states
    return root_char_state, all_extra, met_at_start


def build_turn0_cognition_and_speakers(
    *,
    skip_turn_0_cognition: bool,
    primary_loc_name: str,
    player_loc_id: str,
    primary_char_loc_id: str,
    character: CharacterRecord | None,
    other_characters: Sequence[CharacterRecord],
    extra_states: Sequence[CharacterStateSnapshot],
    loc_map: Mapping[str, str],
    characters_by_id: Mapping[str, CharacterRecord],
    eff_pov_actor_id: str,
    effective_actor_id: str,
) -> tuple[Any, dict[str, Any], str | None, list[str]]:
    """Build Turn-0 CognitionBlock map, active speaker, and speaker order."""
    from app.schemas.character import CognitionBlock

    if skip_turn_0_cognition:
        root_cognition = CognitionBlock(skipped=True)
        root_cognitions: dict[str, CognitionBlock] = {}
    else:
        root_cognitions = {}
        if character is not None and primary_char_loc_id == player_loc_id and character.id != eff_pov_actor_id:
            root_cognition = CognitionBlock(
                recall=f"Standing in {primary_loc_name}, keeping watch.",
                feeling=character.baseline_psyche.mood_label,
                valence=character.baseline_psyche.valence,
                arousal=character.baseline_psyche.arousal,
                want=character.baseline_psyche.default_want,
                plan=character.baseline_psyche.default_plan,
            )
            root_cognitions[character.id] = root_cognition
        else:
            root_cognition = CognitionBlock(skipped=True)
        for extra_char in other_characters:
            if extra_char.id != eff_pov_actor_id and loc_map.get(extra_char.id, player_loc_id) == player_loc_id:
                root_cognitions[extra_char.id] = CognitionBlock(
                    recall=f"Standing in {primary_loc_name}, observing.",
                    feeling=extra_char.baseline_psyche.mood_label,
                    valence=extra_char.baseline_psyche.valence,
                    arousal=extra_char.baseline_psyche.arousal,
                    want=extra_char.baseline_psyche.default_want,
                    plan=extra_char.baseline_psyche.default_plan,
                )

    speaker_list = (
        ([character.id] if character is not None and primary_char_loc_id == player_loc_id and character.id != eff_pov_actor_id else [])
        + [
            s.character_id
            for s in extra_states
            if s.character_id != eff_pov_actor_id
            and s.current_location_id == player_loc_id
            and characters_by_id[s.character_id].character_scope != "world_bundled"
        ]
    )
    active_speaker_id = (
        character.id
        if character is not None and effective_actor_id != "__narrator__" and character.id != eff_pov_actor_id
        else (speaker_list[0] if speaker_list else None)
    )
    return root_cognition, root_cognitions, active_speaker_id, speaker_list


def build_turn0_character_state(
    *,
    turn_id: str,
    char: CharacterRecord,
    location_id: str,
    movement_plan: MovementPlan | None,
    seed_objective_fn: Callable[[CharacterRecord, int], CharacterObjective | None],
    discovered_state: CharacterDiscoveredState | None = None,
    persona_character_id: str | None = None,
    is_active_pov: bool = False,
) -> CharacterStateSnapshot:
    """Construct the initial Turn-0 CharacterStateSnapshot for a participant character."""
    if is_active_pov:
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
            relationship_notes={},
            equipped=list(char.equipped),
            inventory=list(char.inventory),
            discovered_state=discovered_state or CharacterDiscoveredState(
                visited_location_ids=[location_id] if location_id else []
            ),
            care_state=seed_initial_care_state(
                char.baseline_psyche,
                initial_elapsed_minutes=0,
            ),
            movement_plan=None,
        )
    target_id = (persona_character_id or "").strip() or USER_PARTY_MEMBER_ID
    care_state = seed_initial_care_state(
        char.baseline_psyche,
        initial_elapsed_minutes=0,
    )
    if target_id != USER_PARTY_MEMBER_ID and care_state.relations:
        remapped_relations = {}
        for k, rel in care_state.relations.items():
            eff_key = target_id if is_legacy_player_sentinel(k) else k
            eff_rel = (
                rel.model_copy(update={"target_id": eff_key})
                if getattr(rel, "target_id", eff_key) != eff_key
                else rel
            )
            if eff_key not in remapped_relations or not is_legacy_player_sentinel(k):
                remapped_relations[eff_key] = eff_rel
        care_state = care_state.model_copy(update={"relations": remapped_relations})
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
        relationship_notes={target_id: "Acquaintance / Uncertain trust"},
        equipped=list(char.equipped),
        inventory=list(char.inventory),
        discovered_state=discovered_state or CharacterDiscoveredState(
            visited_location_ids=[location_id] if location_id else []
        ),
        care_state=care_state,
        movement_plan=movement_plan,
    )
