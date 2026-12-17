"""Zone 4 ephemeral tail frame and elapsed snapshot state projection."""

from __future__ import annotations

from collections.abc import Sequence

from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
    render_zone4_affective_block,
    seed_initial_care_state,
)
from app.engine.mentions import (
    DecomposedUserMessage,
    sanitize_prose_guidance_for_prompt,
)
from app.engine.context.zone1_static import format_zone4_player_state_sections
from app.engine.parties import render_zone4_party_and_movement_blocks
from app.engine.spatial_access import resolve_player_access_inputs
from app.engine.world_clock import describe_world_timestamp
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    format_item_names,
)
from app.schemas.party import PartyRecord
from app.schemas.persona import (
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.physical import format_physical_state_prompt_value
from app.schemas.turn import (
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationNode,
    LocationProp,
    NeighborLocationView,
    WorldRecord,
    format_scoped_lore_prompt_lines,
)

from app.engine.context.item_directives import format_zone4_speaker_item_directives_block
from app.engine.context.lore_scope import (
    build_container_chain,
    compute_lca_transition_cue,
    select_active_container_lore_for_turn,
    select_active_location_lore_for_turn,
)
from app.engine.context.prompt_blocks import (
    format_zone4_co_present_section,
    format_zone4_epistemic_boundaries_block,
    format_zone4_exits_and_rng,
    format_zone4_location_props_block,
    format_zone4_narrator_directive_block,
    resolve_non_secret_reachable_ids,
)
from app.engine.context.zone2_episodic import format_arc_objective_prompt_line


def _seed_turn0_arc_objective(character: CharacterRecord):
    base_obj = getattr(character.baseline_psyche, "default_objective", None)
    if base_obj is None:
        return None
    return base_obj.model_copy(update={"set_at_turn_depth": 0})

def _project_snapshot_to_elapsed(
    snapshot: CharacterStateSnapshot,
    character: CharacterRecord,
    target_elapsed_minutes: int,
) -> CharacterStateSnapshot:
    """Idempotently project a character's CARE state up to target_elapsed_minutes."""
    target = max(0, int(target_elapsed_minutes))
    if snapshot.care_state is None:
        hydrated = ensure_snapshot_care_state(
            snapshot,
            character.baseline_psyche,
            elapsed_minutes=target,
        )
        return snapshot.model_copy(update={"care_state": hydrated})

    if target <= snapshot.care_state.state_elapsed_minutes:
        return snapshot

    projected = project_care_to_minute(
        snapshot.care_state,
        target_elapsed_minutes=target,
        psyche=character.baseline_psyche,
    )
    return materialize_snapshot_with_care(snapshot, projected)


def resolve_character_previous_state(
    branch_turns: list[TurnNodeRecord],
    character: CharacterRecord,
    fallback_location_id: str,
    *,
    primary_target_id: str | None = None,
) -> CharacterStateSnapshot:
    """Resolve a character's state before the current turn, preserving valid CARE states across narrator turns."""
    eff_primary = (primary_target_id or "").strip() or "user"
    if not branch_turns:
        seeded = seed_initial_care_state(
            character.baseline_psyche,
            initial_elapsed_minutes=0,
            primary_target_id=eff_primary,
        )
        return CharacterStateSnapshot(
            turn_id="turn_root",
            character_id=character.id,
            current_location_id=fallback_location_id,
            mood_label=character.baseline_psyche.mood_label,
            valence=character.baseline_psyche.valence,
            arousal=character.baseline_psyche.arousal,
            active_want=character.baseline_psyche.default_want,
            active_plan=character.baseline_psyche.default_plan,
            arc_objective=_seed_turn0_arc_objective(character),
            relationship_notes={eff_primary: "Acquaintance / Uncertain trust"},
            equipped=list(character.equipped),
            inventory=list(character.inventory),
            care_state=seeded,
        )

    parent_turn = branch_turns[-1]
    parent_elapsed = parent_turn.world_snapshot.campaign_elapsed_minutes
    current_state = parent_turn.character_states.get(
        character.id,
        parent_turn.character_state
        if parent_turn.character_state is not None and parent_turn.character_state.character_id == character.id
        else None,
    )
    if current_state is None:
        seeded = seed_initial_care_state(
            character.baseline_psyche,
            initial_elapsed_minutes=parent_elapsed,
            primary_target_id=eff_primary,
        )
        current_state = CharacterStateSnapshot(
            turn_id=parent_turn.id,
            character_id=character.id,
            current_location_id=fallback_location_id,
            mood_label=character.baseline_psyche.mood_label,
            valence=character.baseline_psyche.valence,
            arousal=character.baseline_psyche.arousal,
            active_want=character.baseline_psyche.default_want,
            active_plan=character.baseline_psyche.default_plan,
            arc_objective=_seed_turn0_arc_objective(character),
            relationship_notes={eff_primary: "Acquaintance / Uncertain trust"},
            equipped=list(character.equipped),
            inventory=list(character.inventory),
            care_state=seeded,
        )

    # Only rewind across narrator turns if current_state holds a detached narrator placeholder
    # or lacks a self-contained CARE snapshot (never overwrite valid narrator-decayed CARE states).
    if current_state.mood_label == "Objective / Detached" or (
        parent_turn.actor_id in ("__narrator__", "__arrival__", "__solo__", "__fast_travel__")
        and current_state.care_state is None
    ):
        for turn in reversed(branch_turns):
            if turn.actor_id in ("__narrator__", "__arrival__", "__solo__", "__fast_travel__"):
                continue
            hist_state = turn.character_states.get(
                character.id,
                turn.character_state
                if turn.character_state is not None and turn.character_state.character_id == character.id
                else None,
            )
            if hist_state and hist_state.mood_label != "Objective / Detached":
                rewound = current_state.model_copy(
                    update={
                        "mood_label": hist_state.mood_label,
                        "valence": hist_state.valence,
                        "arousal": hist_state.arousal,
                        "active_want": hist_state.active_want,
                        "active_plan": hist_state.active_plan,
                        "arc_objective": hist_state.arc_objective,
                        "care_state": hist_state.care_state,
                    }
                )
                if rewound.care_state is None:
                    rewound = rewound.model_copy(
                        update={
                            "care_state": ensure_snapshot_care_state(
                                rewound,
                                character.baseline_psyche,
                                elapsed_minutes=parent_elapsed,
                            )
                        }
                    )
                return rewound

        # Fallback to baseline psyche if no non-narrator turn had custom emotion
        seeded_fallback = seed_initial_care_state(
            character.baseline_psyche,
            initial_elapsed_minutes=parent_elapsed,
        )
        return current_state.model_copy(
            update={
                "mood_label": character.baseline_psyche.mood_label,
                "valence": character.baseline_psyche.valence,
                "arousal": character.baseline_psyche.arousal,
                "active_want": character.baseline_psyche.default_want,
                "active_plan": character.baseline_psyche.default_plan,
                "arc_objective": _seed_turn0_arc_objective(character),
                "care_state": seeded_fallback,
            }
        )

    if current_state.care_state is None:
        current_state = current_state.model_copy(
            update={
                "care_state": ensure_snapshot_care_state(
                    current_state,
                    character.baseline_psyche,
                    elapsed_minutes=parent_elapsed,
                    primary_target_id=eff_primary,
                )
            }
        )
    return current_state


def _resolve_and_format_zone4_exits(
    *,
    neighbors: list[NeighborLocationView],
    newly_discovered_edge_ids: set[str] | None,
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    name_lookup_local: dict[str, str],
    active_location_id: str,
    world_snapshot: WorldStateSnapshot,
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
    eff_parties: list[PartyRecord],
    z4_states: dict[str, CharacterStateSnapshot],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[str, str, str]:
    eff_ctrl_persona = (
        persona_character_id
        if (not player_actor_id or (persona_character_id is not None and player_actor_id == persona_character_id))
        else None
    )
    player_items, player_bypass, escort_items, escort_bypass = resolve_player_access_inputs(
        current_player_state,
        persona_snapshot if (not player_actor_id or player_actor_id == persona_character_id) else None,
        eff_parties,
        z4_states,
        active_location_id=active_location_id,
        player_actor_id=player_actor_id,
        persona_character_id=eff_ctrl_persona,
    )
    return format_zone4_exits_and_rng(
        neighbors=neighbors,
        newly_discovered_edge_ids=newly_discovered_edge_ids,
        recalled_items=recalled_items,
        pre_turn=pre_turn,
        name_lookup_local=name_lookup_local,
        active_location_id=active_location_id,
        edge_block_overrides=world_snapshot.edge_block_overrides,
        player_items=player_items,
        player_bypass_blocked_links=player_bypass,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass,
    )


def build_zone4_ephemeral_tail_frame(
    *,
    user_message: str,
    character: CharacterRecord | None,
    world_snapshot: WorldStateSnapshot,
    character_state: CharacterStateSnapshot | None,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    present_characters: list[CharacterRecord] | None = None,
    all_character_states: dict[str, CharacterStateSnapshot] | None = None,
    character_name_map: dict[str, str] | None = None,
    is_narrator: bool = False,
    is_solo: bool = False,
    narrative_mode: str | None = None,
    narrator_directive: str | None = None,
    established_cognition: CognitionBlock | None = None,
    established_cognitions: dict[str, CognitionBlock] | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    world: WorldRecord | None = None,
    origin_location_id: str | None = None,
    active_parties: list[PartyRecord] | None = None,
    newly_discovered_edge_ids: set[str] | None = None,
    visible_location_props: list[LocationProp] | None = None,
    newly_revealed_prop_ids: set[str] | None = None,
    newly_spawned_prop_ids: set[str] | None = None,
    narrative_voice: str | None = None,
    routing_prompt_addendum: str = "",
    recent_arrivals_cue: str = "",
    non_secret_reachable_location_ids: set[str] | None = None,
    prose_guidance: str | None = None,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    dormant_bundled_characters: Sequence[CharacterRecord] | None = None,
    threshold_characters: Sequence[CharacterRecord] | None = None,
    threshold_target_location_id: str | None = None,
    threshold_empty_room: bool = False,
    wait_interruption_notes: Sequence[str] = (),
    threshold_visitors_cue: str | None = None,
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> str:
    """Zone 4: Dynamic turn-specific context injected at the tail of the prompt."""
    use_subject_char = subject_character is not None and (
        persona_snapshot is None or subject_character.character_scope != "campaign_persona"
    )
    player_label = (
        (subject_character.name.strip() or "Player")
        if use_subject_char and subject_character is not None
        else (
            persona_snapshot.name.strip()
            if persona_snapshot and persona_snapshot.name and persona_snapshot.name.strip()
            else "Player"
        )
    )
    name_lookup_local = dict(character_name_map or {})
    for pc in present_characters or []:
        name_lookup_local.setdefault(pc.id, pc.name)

    eff_parties = list(active_parties) if active_parties is not None else list(world_snapshot.parties or [])
    z4_states = (
        all_character_states
        if all_character_states is not None
        else ({character.id: character_state} if character is not None and character_state is not None else {})
    )
    exits_text, memories_text, rng_section = _resolve_and_format_zone4_exits(
        neighbors=neighbors, newly_discovered_edge_ids=newly_discovered_edge_ids,
        recalled_items=recalled_items, pre_turn=pre_turn, name_lookup_local=name_lookup_local,
        active_location_id=active_location.id, world_snapshot=world_snapshot,
        current_player_state=current_player_state, persona_snapshot=persona_snapshot,
        eff_parties=eff_parties, z4_states=z4_states,
        player_actor_id=primary_target_id, persona_character_id=persona_character_id,
    )

    env_tags = ", ".join(active_location.environmental_tags) if active_location.environmental_tags else "None"
    scene_flags_text = (
        ", ".join(world_snapshot.scene_flags)
        if world_snapshot.scene_flags
        else "None"
    )
    eq_names = format_item_names(character_state.equipped) if character_state is not None else []
    inv_names = format_item_names(character_state.inventory) if character_state is not None else []
    equipped_text = ", ".join(eq_names) if eq_names else "None"
    inventory_text = ", ".join(inv_names) if inv_names else "None"

    co_present_section = format_zone4_co_present_section(
        is_solo=is_solo,
        character=character,
        present_characters=present_characters,
        all_character_states=all_character_states,
        established_cognitions=established_cognitions,
        pre_turn=pre_turn,
        persona_snapshot=persona_snapshot,
        campaign_elapsed_minutes=world_snapshot.campaign_elapsed_minutes,
        narrative_voice=narrative_voice,
        primary_target_id=primary_target_id,
        player_label=player_label, include_item_directives=not is_narrator,
    )

    if is_narrator:
        mind_state_section = format_zone4_narrator_directive_block(
            narrative_mode=narrative_mode,
            narrator_directive=narrator_directive,
        )
        user_tail = f"Director / Narrator Request:\n{user_message}"
    elif is_solo or character is None or character_state is None:
        remote_solo_note = (
            "\n    - Remote comms exception: You MAY depict off-site characters listed in <remote_comms_participants> replying strictly over the comms channel without moving them into the room."
            if remote_comms_characters
            else ""
        )
        mind_state_section = (
            "  <solo_scene_directive>\n"
            "    The protagonist is acting alone in this empty location.\n"
            "    - Depict concrete environmental, sensory, and spatial outcomes of the user's action.\n"
            "    - Treat any Starting Physical State below as where the protagonist begins this turn (not a frozen pose)—depict stance, orientation, and spatial transitions explicitly in prose rather than skipping or leaving them ambiguous.\n"
            "    - Honor any <mechanics_outcome> roll tier strictly without narrating absent NPC reactions.\n"
            "    - Keep absent campaign characters strictly off-screen unless triggered via remote comms."
            f"{remote_solo_note}\n"
            "  </solo_scene_directive>"
        )
        user_tail = f"User Action / Dialogue:\n{user_message}"
    else:
        char_roll_for_anchor = pre_turn.character_rolls.get(character.id) or (
            pre_turn.resolved_roll
            if pre_turn.resolved_roll and pre_turn.resolved_roll.character_id in (None, character.id)
            else None
        )
        active_care = ensure_snapshot_care_state(
            character_state,
            character.baseline_psyche,
            elapsed_minutes=world_snapshot.campaign_elapsed_minutes,
            primary_target_id=primary_target_id,
        )
        active_cog = (established_cognitions or {}).get(character.id) or established_cognition
        if active_cog is not None and not active_cog.skipped:
            active_care = compute_provisional_cognition_preview(
                active_care,
                active_cog.to_feeling_impulse(),
                roll_outcome=char_roll_for_anchor.outcome_tier if char_roll_for_anchor else None,
                composure_resilience=character.baseline_psyche.temperament.composure_resilience,
            )

        co_present_npc_ids = {
            c.id for c in (present_characters or []) if c.id != character.id
        }
        affective_block = render_zone4_affective_block(
            active_care,
            character_name=character.name,
            persona_name=player_label if (use_subject_char or persona_snapshot) else None,
            character_name_map=name_lookup_local,
            active_speaker_id=pre_turn.active_speaker_id,
            co_present_ids=co_present_npc_ids,
            max_npc_edges=2,
            primary_target_id=primary_target_id,
        )
        indented_affective = "\n".join("  " + ln for ln in affective_block.splitlines())

        if char_roll_for_anchor and char_roll_for_anchor.outcome_tier in ("Critical Failure", "Critical Success"):
            anchor_line = f"    Behavioral Anchor: This turn resulted in a [{char_roll_for_anchor.outcome_tier}]—sharp emotional, physical, and behavioral shifts are explicitly required.\n"
        elif active_care.composure <= 0.35:
            anchor_line = "    Behavioral Anchor: Composure is [STRAINED/SHATTERED] (masking collapsed)—subconscious tension, micro-expressions, trembling, voice breaks, or involuntary defensive escalation MUST leak into dialogue and action.\n"
        elif active_care.composure >= 0.70:
            anchor_line = "    Behavioral Anchor: Composure is [DISCIPLINED/HIGH]—mask internal feelings behind controlled decorum and professional stillness; do NOT blurt out raw private thoughts.\n"
        else:
            anchor_line = "    Behavioral Anchor: Ground outward speech, cadence, and micro-expressions in the affective state and self-control directives above.\n"
        speaker_phys = format_physical_state_prompt_value(character_state.physical_stance, character_state.physical_context)
        speaker_phys_line = f"    Starting Physical State: {speaker_phys}\n" if speaker_phys else ""
        arc_obj_zone4_line = format_arc_objective_prompt_line(
            character_state.arc_objective, world_timestamp=world_snapshot.world_timestamp,
            temperament_archetype=character.baseline_psyche.temperament.archetype, for_cognition=False,
        )
        speaker_item_directives_block = format_zone4_speaker_item_directives_block(
            character_state.equipped, character_state.inventory,
            character_id=character.id, primary_target_id=primary_target_id,
        )
        mind_state_section = (
            f"{indented_affective}\n"
            f'  <character_equipment_and_goals character="{character.name}">\n'
            f"{arc_obj_zone4_line}    Previous Want: {character_state.active_want}\n    Previous Plan: {character_state.active_plan}\n"
            f"{speaker_phys_line}    Equipped / Worn: {equipped_text}\n    Carried Inventory: {inventory_text}\n"
            f"{speaker_item_directives_block}{anchor_line}"
            f"    Physical Continuity: Treat any Starting Physical State above or below as where each participant begins this turn (not a frozen pose)—depict stance, orientation, and spatial transitions explicitly in prose rather than skipping or leaving them ambiguous.\n"
            f"  </character_equipment_and_goals>"
        )
        user_tail = f"User Action / Dialogue:\n{user_message}"

    established_cognition_section = ""
    if not is_narrator and not is_solo:
        if established_cognitions:
            cog_blocks: list[str] = []
            present_chars = present_characters or [character]
            primary_id = pre_turn.active_speaker_id or character.id
            from app.engine.choices import cognition_dispatch_order
            choice_target_ids = set(pre_turn.choice_resolutions.keys())
            ordered_chars = cognition_dispatch_order(
                present_chars,
                primary_id=primary_id,
                choice_target_ids=choice_target_ids,
            )
            for pc in ordered_chars:
                cog = established_cognitions.get(pc.id)
                if not cog or cog.skipped:
                    continue
                role_label = "primary_speaker" if pc.id == primary_id else "co_present"
                pc_roll = pre_turn.character_rolls.get(pc.id) or (
                    pre_turn.resolved_roll
                    if pre_turn.resolved_roll and pre_turn.resolved_roll.character_id in (None, pc.id)
                    else None
                )
                effective_roll = cog.roll_outcome_tier or (pc_roll.outcome_tier if pc_roll else None)
                roll_attr = f' roll_outcome="{effective_roll}"' if effective_roll else ""
                tone_attr = f' tone="{cog.feeling_tone}"' if cog.feeling_tone else ""
                int_attr = f' intensity="{cog.feeling_intensity}"' if cog.feeling_intensity else ""
                agency_attr = f' agency="{cog.feeling_agency}"' if cog.feeling_agency else ""
                threat_attr = f' threat="{cog.scene_threat}"' if cog.scene_threat else ""
                coping_attr = f' coping="{cog.scene_coping}"' if cog.scene_coping else ""
                cog_blocks.append(
                    f'  <character_active_cognition character="{pc.name}" character_id="{pc.id}" role="{role_label}"{roll_attr}>\n'
                    f"    <feeling{tone_attr}{int_attr}{agency_attr}{threat_attr}{coping_attr}>{cog.feeling}</feeling>\n"
                    f"    <want>{cog.want}</want>\n"
                    f"    <plan>\n{cog.plan}\n    </plan>\n"
                    f"  </character_active_cognition>"
                )
            if cog_blocks:
                if narrative_voice == "first_person":
                    multi_actor_dir = (
                        "    CRITICAL: Internal thoughts, emotional feelings, and tactical plans have already been established above in <character_active_cognition>.\n"
                        f"    Write strictly from {character.name}'s 1st-person (\"I\") POV, executing {character.name}'s plan while rendering co-present characters' spoken dialogue and actions strictly as observable outward behavior (never narrate their private thoughts telepathically).\n"
                        "    Address the player in 2nd person (\"you\"). Do NOT output <cognition> blocks.\n"
                    )
                else:
                    multi_actor_dir = (
                        "    CRITICAL: Internal thoughts, emotional feelings, and tactical plans for the characters have already been established above in <character_active_cognition>.\n"
                        "    Do NOT output <cognition> blocks. Output ONLY immersive 3rd-person Storyteller prose portraying the NPC(s) executing these plans while addressing the player in 2nd person (\"you\").\n"
                    )
                established_cognition_section = (
                    "\n"
                    + "\n".join(cog_blocks)
                    + "\n  <actor_directive>\n"
                    + multi_actor_dir
                    + "  </actor_directive>"
                )
        elif established_cognition:
            ec_roll = pre_turn.character_rolls.get(character.id) or (
                pre_turn.resolved_roll
                if pre_turn.resolved_roll and pre_turn.resolved_roll.character_id in (None, character.id)
                else None
            )
            effective_ec_roll = established_cognition.roll_outcome_tier or (ec_roll.outcome_tier if ec_roll else None)
            ec_roll_attr = f' roll_outcome="{effective_ec_roll}"' if effective_ec_roll else ""
            ec_tone_attr = f' tone="{established_cognition.feeling_tone}"' if established_cognition.feeling_tone else ""
            ec_int_attr = f' intensity="{established_cognition.feeling_intensity}"' if established_cognition.feeling_intensity else ""
            ec_agency_attr = f' agency="{established_cognition.feeling_agency}"' if established_cognition.feeling_agency else ""
            ec_threat_attr = f' threat="{established_cognition.scene_threat}"' if established_cognition.scene_threat else ""
            ec_coping_attr = f' coping="{established_cognition.scene_coping}"' if established_cognition.scene_coping else ""
            if narrative_voice == "storyteller":
                single_actor_dir = (
                    f"    CRITICAL: {character.name}'s internal thoughts and immediate plan for this turn have already been established above in <character_active_cognition>.\n"
                    f"    Do NOT output <cognition> blocks. Output ONLY immersive 3rd-person Storyteller prose portraying {character.name} embodying this feeling and executing this plan while addressing the player in 2nd person (\"you\").\n"
                )
            else:
                single_actor_dir = (
                    "    CRITICAL: Your character's internal thoughts and immediate plan for this turn have already been established above in <character_active_cognition>.\n"
                    "    Do NOT output <cognition> blocks. Output ONLY immersive, in-character narrative prose embodying this feeling and executing this plan, addressing the player in 2nd person (\"you\").\n"
                )
            established_cognition_section = (
                f'\n  <character_active_cognition character="{character.name}"{ec_roll_attr}>\n'
                f"    <recall>\n{established_cognition.recall}\n    </recall>\n"
                f"    <feeling{ec_tone_attr}{ec_int_attr}{ec_agency_attr}{ec_threat_attr}{ec_coping_attr}>{established_cognition.feeling}</feeling>\n"
                f"    <want>{established_cognition.want}</want>\n"
                f"    <plan>\n{established_cognition.plan}\n    </plan>\n"
                f"  </character_active_cognition>\n"
                f"  <actor_directive>\n"
                f"{single_actor_dir}"
                f"  </actor_directive>"
            )

    selected_local_lore = select_active_location_lore_for_turn(
        active_location,
        user_message=user_message,
        pre_turn=pre_turn,
        narrator_directive=narrator_directive,
    )
    local_lore_block = ""
    if selected_local_lore:
        local_lore_lines = format_scoped_lore_prompt_lines(selected_local_lore, indent="      ")
        local_lore_block = f"\n    <local_lore>\n{local_lore_lines}\n    </local_lore>"

    container_chain = build_container_chain(active_location, world.containers) if world else []
    spatial_hierarchy_block = ""
    if container_chain:
        spatial_hierarchy_block = (
            f"\n    <spatial_hierarchy>{' > '.join(c.name for c in container_chain)}</spatial_hierarchy>"
        )

    parent_container_block = ""
    if container_chain and container_chain[-1].depth == 1:
        imm_cont = container_chain[-1]
        cont_body = (imm_cont.description or "").strip()
        cont_env = (
            ", ".join(imm_cont.environmental_tags)
            if imm_cont.environmental_tags
            else "None"
        )
        selected_cont_lore = select_active_container_lore_for_turn(
            imm_cont,
            user_message=user_message,
            pre_turn=pre_turn,
            narrator_directive=narrator_directive,
            max_ambient_entries=2,
        )
        cont_lore_block = ""
        if selected_cont_lore:
            cont_lore_lines = format_scoped_lore_prompt_lines(selected_cont_lore, indent="        ")
            cont_lore_block = f"\n      <container_lore>\n{cont_lore_lines}\n      </container_lore>"
        parent_container_block = (
            f'\n    <parent_container name="{imm_cont.name}">\n'
            f"      {cont_body}\n"
            f"      Atmosphere: {cont_env}\n"
            f"      *(Ground container ambiance subtly on entry; avoid repeating verbatim on subsequent turns.)*"
            f"{cont_lore_block}\n"
            f"    </parent_container>"
        )

    transition_cue_block = ""
    if world and origin_location_id:
        origin_loc = next(
            (loc for loc in world.locations if loc.id == origin_location_id),
            None,
        )
        if origin_loc is not None:
            transition_cue_block = compute_lca_transition_cue(
                origin_loc, active_location, world.containers
            )

    player_gear_section, player_phys_section, narrator_continuity_section = (
        format_zone4_player_state_sections(
            player_label=player_label,
            use_subject_char=use_subject_char,
            subject_character=subject_character,
            subject_state=subject_state,
            persona_snapshot=persona_snapshot,
            current_player_state=current_player_state,
            is_narrator=is_narrator,
            narrative_mode=narrative_mode,
            co_present_section=co_present_section,
        )
    )

    directed_cues_section = ""
    if decomposed_message and decomposed_message.whispers:
        whisper_lines = []
        for w in decomposed_message.whispers:
            pts = []
            if w.speech_parts:
                pts.append(f"Spoken Dialogue: {w.speech_parts}")
            if w.sensory_parts:
                pts.append(f"Sensory/Perception: {w.sensory_parts}")
            whisper_lines.append(f"    - @{w.character_name} ({w.target_scope.value.upper()}): {'; '.join(pts)}")
        directed_cues_section = (
            "\n  <directed_character_cues>\n"
            + "\n".join(whisper_lines)
            + "\n    CRITICAL DIRECTIVE: Characters are only aware of their own private perceptions and words spoken aloud in the room. Characters must NOT metagame each other's private sensory observations.\n"
            "  </directed_character_cues>"
        )

    from app.engine.context.remote_comms import build_zone4_remote_comms_block

    remote_comms_section = (
        build_zone4_remote_comms_block(
            remote_characters=remote_comms_characters,
            remote_comms_medium=remote_comms_medium,
            all_character_states=all_character_states,
            established_cognitions=established_cognitions,
            pre_turn=pre_turn,
            persona_snapshot=persona_snapshot,
            active_parties=eff_parties,
            world=world,
            campaign_elapsed_minutes=world_snapshot.campaign_elapsed_minutes,
            primary_target_id=primary_target_id,
            player_label=player_label, include_item_directives=not is_narrator,
        )
        if not is_narrator and remote_comms_characters
        else ""
    )
    eff_reachable_ids = non_secret_reachable_location_ids
    if eff_reachable_ids is None and world is not None:
        eff_reachable_ids = resolve_non_secret_reachable_ids(
            world,
            revealed_edge_ids=world_snapshot.revealed_edge_ids or (),
            visited_location_ids=world_snapshot.visited_location_ids or (),
            active_location_id=active_location.id,
        )
    eff_cognitions = (
        established_cognitions
        if established_cognitions
        else (
            {character.id: established_cognition}
            if character is not None and established_cognition is not None
            else None
        )
    )
    addressed_ids = {w.character_id for w in decomposed_message.whispers if w.target_scope.value == "local"} if decomposed_message and decomposed_message.whispers else None
    party_and_movement_section = render_zone4_party_and_movement_blocks(
        active_parties=eff_parties,
        active_location_id=active_location.id,
        active_location_name=active_location.name,
        present_characters=present_characters or ([] if (is_solo or character is None) else [character]),
        pre_turn=pre_turn,
        established_cognitions=eff_cognitions,
        character_name_map=name_lookup_local,
        persona_name=player_label if (use_subject_char or persona_snapshot) else None,
        character_states=z4_states,
        world_timestamp=world_snapshot.world_timestamp,
        world_edges=world.edges if world is not None else (),
        location_names={loc.id: loc.name for loc in world.locations} if world is not None else {active_location.id: active_location.name},
        non_secret_reachable_location_ids=eff_reachable_ids,
        is_narrator=is_narrator,
        is_solo=is_solo,
        user_message=user_message,
        addressed_character_ids=addressed_ids,
        player_actor_id=primary_target_id,
        persona_character_id=persona_character_id,
    )

    location_props_block = format_zone4_location_props_block(
        visible_location_props=visible_location_props,
        newly_revealed_prop_ids=newly_revealed_prop_ids,
        newly_spawned_prop_ids=newly_spawned_prop_ids,
        is_narrator=is_narrator,
        narrative_mode=narrative_mode,
    )

    routing_directive_block = (
        f"\n  <routing_style_directive>\n    {routing_prompt_addendum.strip()}\n  </routing_style_directive>"
        if routing_prompt_addendum and routing_prompt_addendum.strip()
        else ""
    )

    arrivals_block = (
        f"\n  {recent_arrivals_cue.strip()}"
        if recent_arrivals_cue and recent_arrivals_cue.strip()
        else ""
    )

    epistemic_boundaries_block = format_zone4_epistemic_boundaries_block(
        is_narrator=is_narrator,
        is_solo=is_solo,
        present_characters=present_characters,
        states_map=all_character_states
        or ({character.id: character_state} if character is not None and character_state is not None else {}),
        active_location_name=active_location.name,
        recalled_items=recalled_items,
    )
    from app.engine.context.threshold import (
        build_zone4_threshold_block,
        format_search_and_background_blocks,
    )

    search_directive_block, background_locals_block, prose_guidance_block = (
        format_search_and_background_blocks(
            is_search_action=pre_turn.is_search_action,
            dormant_bundled_characters=dormant_bundled_characters,
            prose_guidance=prose_guidance,
            sanitize_prose_guidance_fn=sanitize_prose_guidance_for_prompt,
        )
    )
    threshold_section = build_zone4_threshold_block(
        world=world, active_location=active_location, neighbors=neighbors, world_snapshot=world_snapshot,
        all_character_states=z4_states, character_name_map=name_lookup_local, active_parties=eff_parties,
        persona_snapshot=persona_snapshot, pre_turn=pre_turn, established_cognitions=eff_cognitions,
        threshold_characters=threshold_characters, threshold_target_location_id=threshold_target_location_id,
        threshold_empty_room=threshold_empty_room, wait_interruption_notes=wait_interruption_notes,
        visitors_cue_override=threshold_visitors_cue, is_narrator=is_narrator,
        primary_target_id=primary_target_id, persona_character_id=persona_character_id,
        player_label=player_label, include_item_directives=not is_narrator,
    )

    return (
        "<scene_context>\n"
        f"  <world_clock>{describe_world_timestamp(world_snapshot.world_timestamp)}</world_clock>\n"
        f"  <scene_flags>{scene_flags_text}</scene_flags>\n"
        f"  <active_location name=\"{active_location.name}\">{spatial_hierarchy_block}{parent_container_block}\n"
        f"    {active_location.description}\n"
        f"    Props & Atmosphere: {env_tags}{local_lore_block}{location_props_block}\n"
        f"  </active_location>{transition_cue_block}{co_present_section}{background_locals_block}{party_and_movement_section}{arrivals_block}{epistemic_boundaries_block}\n"
        f"  <connected_locations>\n{exits_text}\n  </connected_locations>\n"
        f"  <recalled_memories_and_lore>\n{memories_text}\n  </recalled_memories_and_lore>\n"
        f"  <auxiliary_prompt_analysis>\n"
        f"    User Tone/Sentiment: {pre_turn.user_sentiment}\n"
        f"    Subtext Cue: {pre_turn.subtext_interpretation}\n"
        f"    Spatial Intent: {pre_turn.spatial_intent}"
        f"{f' ({pre_turn.target_location_hint})' if pre_turn.target_location_hint else ''}\n"
        f"  </auxiliary_prompt_analysis>{rng_section}\n"
        f"{mind_state_section}"
        f"{search_directive_block}"
        f"{established_cognition_section}"
        f"{player_gear_section}"
        f"{player_phys_section}"
        f"{narrator_continuity_section}"
        f"{directed_cues_section}"
        f"{remote_comms_section}"
        f"{threshold_section}"
        f"{routing_directive_block}"
        f"{prose_guidance_block}\n"
        "</scene_context>\n\n"
        f"{user_tail}"
    )
