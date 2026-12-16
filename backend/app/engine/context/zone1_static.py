"""Zone 1 KV-cached static system prompt assembly and discovered-persona views."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.prompts import (
    get_default_prompt,
    render_template,
)
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
)
from app.schemas.persona import (
    PersonaItemInstance,
    PersonaLoreEntry,
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.physical import format_physical_state_prompt_value
from app.schemas.turn import NarrativeVoice
from app.schemas.world import WorldRecord

@dataclass(frozen=True)
class DiscoveredPersonaView:
    """Subset of persona traits known to a specific character at turn execution time."""

    persona_id: str
    name: str
    physical_appearance: str
    revealed_age: str | None
    visible_equipped: list[PersonaItemInstance | ItemInstance]
    known_inventory: list[PersonaItemInstance | ItemInstance]
    known_lore: list[PersonaLoreEntry]


def _resolve_character_subject_view(
    subject_character: CharacterRecord,
    subject_state: CharacterStateSnapshot | None,
    unlocked_keys: list[str] | set[str] | None,
) -> DiscoveredPersonaView:
    keys = set(unlocked_keys or ())
    revealed_age = (
        str(subject_character.age)
        if subject_character.age and (not subject_character.age_is_secret or "age" in keys)
        else None
    )
    eq_pool = subject_state.equipped if subject_state is not None else subject_character.equipped
    inv_pool = subject_state.inventory if subject_state is not None else subject_character.inventory
    visible_equipped: list[PersonaItemInstance | ItemInstance] = [
        it for it in eq_pool if not it.is_secret or it.id in keys
    ]
    known_inventory: list[PersonaItemInstance | ItemInstance] = [
        it for it in inv_pool if not it.is_secret or it.id in keys
    ]
    known_lore = [
        l for l in subject_character.lore_entries if not l.is_secret or l.id in keys
    ]
    app_parts: list[str] = []
    if subject_character.build_and_height and subject_character.build_and_height.strip():
        app_parts.append(subject_character.build_and_height.strip())
    if subject_character.distinctive_features:
        app_parts.append(f"Distinctive features: {', '.join(subject_character.distinctive_features)}")
    appearance_str = "; ".join(app_parts) if app_parts else subject_character.physical_appearance
    return DiscoveredPersonaView(
        persona_id=subject_character.id,
        name=subject_character.name,
        physical_appearance=appearance_str,
        revealed_age=revealed_age,
        visible_equipped=visible_equipped,
        known_inventory=known_inventory,
        known_lore=known_lore,
    )


def resolve_character_known_persona(
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    unlocked_keys: list[str] | set[str] | None,
    *,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> DiscoveredPersonaView | None:
    """Resolve the epistemically filtered view of the player persona or POV actor for an NPC."""
    if subject_character is not None and (
        persona_snapshot is None or subject_character.character_scope != "campaign_persona"
    ):
        return _resolve_character_subject_view(subject_character, subject_state, unlocked_keys)
    if persona_snapshot is None:
        return (
            _resolve_character_subject_view(subject_character, subject_state, unlocked_keys)
            if subject_character is not None
            else None
        )
    keys = set(unlocked_keys or [])

    revealed_age = None
    if persona_snapshot.age:
        if not persona_snapshot.age_is_secret or "age" in keys:
            revealed_age = str(persona_snapshot.age)

    equipped_pool = (
        current_player_state.equipped
        if current_player_state is not None
        else persona_snapshot.equipped
    )
    inventory_pool = (
        current_player_state.inventory
        if current_player_state is not None
        else persona_snapshot.inventory
    )

    visible_equipped: list[PersonaItemInstance | ItemInstance] = [
        it for it in equipped_pool if not it.is_secret or it.id in keys
    ]
    known_inventory: list[PersonaItemInstance | ItemInstance] = [
        it for it in inventory_pool if not it.is_secret or it.id in keys
    ]
    known_lore = [
        l for l in persona_snapshot.lore_entries if not l.is_secret or l.id in keys
    ]

    app_parts: list[str] = []
    if persona_snapshot.build_and_height and persona_snapshot.build_and_height.strip():
        app_parts.append(persona_snapshot.build_and_height.strip())
    if persona_snapshot.distinctive_features:
        app_parts.append(f"Distinctive features: {', '.join(persona_snapshot.distinctive_features)}")
    appearance_str = "; ".join(app_parts) if app_parts else persona_snapshot.physical_appearance

    return DiscoveredPersonaView(
        persona_id=persona_snapshot.id,
        name=persona_snapshot.name,
        physical_appearance=appearance_str,
        revealed_age=revealed_age,
        visible_equipped=visible_equipped,
        known_inventory=known_inventory,
        known_lore=known_lore,
    )


def _keys_for_subject(
    cstate: CharacterStateSnapshot,
    *,
    subject_actor_id: str | None,
    persona_character_id: str | None,
) -> list[str]:
    if not subject_actor_id:
        return list(cstate.unlocked_persona_keys)
    scoped = list((cstate.actor_disclosures or {}).get(subject_actor_id, ()))
    if not persona_character_id or subject_actor_id == persona_character_id:
        return list(dict.fromkeys([*scoped, *cstate.unlocked_persona_keys]))
    return scoped


def build_all_character_known_personas(
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    all_character_states: dict[str, CharacterStateSnapshot],
    *,
    subject_actor_id: str | None = None,
    persona_character_id: str | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> dict[str, DiscoveredPersonaView]:
    """Precompute known persona or active-POV views for every character in the turn context."""
    if persona_snapshot is None and subject_character is None:
        return {}
    res: dict[str, DiscoveredPersonaView] = {}
    for cid, cstate in all_character_states.items():
        keys = _keys_for_subject(
            cstate,
            subject_actor_id=subject_actor_id,
            persona_character_id=persona_character_id,
        )
        view = resolve_character_known_persona(
            persona_snapshot,
            current_player_state,
            keys,
            subject_character=subject_character,
            subject_state=subject_state,
        )
        if view is not None:
            res[cid] = view
    return res


def format_zone1_player_protagonist_block(
    persona_snapshot: PersonaRecord | None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Format static protagonist identity block for Zone 1.

    Guarantees 100% KV-cache reuse because player attributes in Zone 1
    are immutable for the active POV.
    """
    if subject_character is not None and (
        persona_snapshot is None or subject_character.character_scope != "campaign_persona"
    ):
        lines = ["\n\n=== PLAYER / PROTAGONIST ===", f"Name: {subject_character.name}"]
        demographics: list[str] = []
        if subject_character.species and subject_character.species.strip():
            demographics.append(f"Species: {subject_character.species.strip()}")
        if subject_character.sex and subject_character.sex.strip():
            demographics.append(f"Sex: {subject_character.sex.strip()}")
        if subject_character.pronouns and subject_character.pronouns.strip():
            demographics.append(f"Pronouns: {subject_character.pronouns.strip()}")
        if demographics:
            lines.append(" | ".join(demographics))

        if subject_character.build_and_height and subject_character.build_and_height.strip():
            height_val = subject_character.build_and_height.strip()
            height_label = "Build & Height" if "," in height_val else "Height"
            lines.append(f"{height_label}: {height_val}")
        if subject_character.distinctive_features:
            lines.append(f"Distinctive Features: {', '.join(subject_character.distinctive_features)}")

        if subject_character.character_bio and subject_character.character_bio.strip():
            lines.append(f"Bio: {subject_character.character_bio.strip()}")
        elif subject_character.physical_appearance and subject_character.physical_appearance.strip():
            lines.append(f"Physical Appearance: {subject_character.physical_appearance.strip()}")

        lines.append("Note: This is the player character. Do NOT speak, decide, or act on behalf of the player.")
        return "\n".join(lines)

    if not persona_snapshot:
        return ""
    lines = ["\n\n=== PLAYER / PROTAGONIST ===", f"Name: {persona_snapshot.name}"]
    demographics: list[str] = []
    if persona_snapshot.species and persona_snapshot.species.strip():
        demographics.append(f"Species: {persona_snapshot.species.strip()}")
    if persona_snapshot.sex and persona_snapshot.sex.strip():
        demographics.append(f"Sex: {persona_snapshot.sex.strip()}")
    if persona_snapshot.pronouns and persona_snapshot.pronouns.strip():
        demographics.append(f"Pronouns: {persona_snapshot.pronouns.strip()}")
    if demographics:
        lines.append(" | ".join(demographics))

    if persona_snapshot.build_and_height and persona_snapshot.build_and_height.strip():
        height_val = persona_snapshot.build_and_height.strip()
        height_label = "Build & Height" if "," in height_val else "Height"
        lines.append(f"{height_label}: {height_val}")
    if persona_snapshot.distinctive_features:
        lines.append(f"Distinctive Features: {', '.join(persona_snapshot.distinctive_features)}")

    if persona_snapshot.persona_bio and persona_snapshot.persona_bio.strip():
        lines.append(f"Persona Bio: {persona_snapshot.persona_bio.strip()}")
    elif persona_snapshot.physical_appearance and persona_snapshot.physical_appearance.strip():
        lines.append(f"Physical Appearance: {persona_snapshot.physical_appearance.strip()}")

    lines.append("Note: This is the player character. Do NOT speak, decide, or act on behalf of the player.")
    return "\n".join(lines)


def format_zone4_player_state_sections(
    *,
    player_label: str,
    use_subject_char: bool,
    subject_character: CharacterRecord | None,
    subject_state: CharacterStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    is_narrator: bool,
    narrative_mode: str | None,
    co_present_section: str,
) -> tuple[str, str, str]:
    """Render Zone 4 player visible equipment, starting physical state, and narrator continuity."""
    player_gear_section = ""
    eq_items: Sequence[ItemInstance | PersonaItemInstance] = ()
    gear_owner = player_label
    if use_subject_char and subject_character is not None:
        eq_items = list(
            subject_state.equipped if subject_state is not None else subject_character.equipped
        )
    elif persona_snapshot is not None:
        gear_owner = persona_snapshot.name
        eq_items = list(
            current_player_state.equipped if current_player_state is not None else persona_snapshot.equipped
        )
    vis_eq = [it.name for it in eq_items if not it.is_secret]
    if vis_eq:
        player_gear_section = (
            f"\n  <player_visible_equipment player=\"{gear_owner}\">\n"
            f"    Equipped / Worn: {', '.join(vis_eq)}\n"
            f"  </player_visible_equipment>"
        )

    if use_subject_char and subject_character is not None:
        player_phys_str = (
            format_physical_state_prompt_value(
                subject_state.physical_stance, subject_state.physical_context
            )
            if subject_state is not None
            else ""
        )
    elif current_player_state is not None:
        player_phys_str = format_physical_state_prompt_value(
            current_player_state.physical_stance, current_player_state.physical_context
        )
    elif subject_state is not None:
        player_phys_str = format_physical_state_prompt_value(
            subject_state.physical_stance, subject_state.physical_context
        )
    else:
        player_phys_str = ""
    player_phys_section = (
        f'\n  <player_physical_state player="{player_label}">\n'
        f"    Starting Physical State: {player_phys_str}\n"
        f"  </player_physical_state>"
        if player_phys_str
        else ""
    )
    narrator_continuity_section = (
        "\n  <physical_continuity>Treat any Starting Physical State above as where each participant begins this turn (not a frozen pose)—depict stance, orientation, and spatial transitions explicitly in prose rather than skipping or leaving them ambiguous.</physical_continuity>"
        if is_narrator
        and narrative_mode != "describe"
        and (bool(player_phys_str) or "Starting Physical State:" in co_present_section)
        else ""
    )
    return player_gear_section, player_phys_section, narrator_continuity_section


def build_zone1_narrator_system_prompt(
    world: WorldRecord,
    prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Zone 1: Strictly static system prompt prefix for the Narrator Meta-Actor."""
    template = prompt_template or get_default_prompt("narrator_zone1_system")
    base = render_template(
        template,
        world_name=world.name,
        genre=world.global_rules.genre,
        tone=world.global_rules.tone,
        setting_overview=world.global_rules.setting_overview,
        tech_or_magic_rules=world.global_rules.tech_or_magic_rules,
    )
    return base + format_zone1_player_protagonist_block(
        persona_snapshot, subject_character=subject_character
    )


def build_zone1_solo_system_prompt(
    world: WorldRecord,
    prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Zone 1: Static system prompt prefix for solo-room player action narration."""
    base = build_zone1_narrator_system_prompt(
        world,
        prompt_template=prompt_template,
        persona_snapshot=persona_snapshot,
        subject_character=subject_character,
    )
    return (
        base
        + "\n\n=== SOLO SCENE PROTOCOL ===\n"
        "The protagonist is currently alone in an empty location with no co-present companions or NPCs.\n"
        "- Depict the tangible environmental, spatial, physical, and sensory consequences of the protagonist's action.\n"
        "- When <mechanics_outcome> is provided, strictly honor its outcome tier (failures fail cleanly or complicate the attempt; successes achieve it proportionally).\n"
        "- NEVER invent, teleport, or introduce absent characters into an empty location.\n"
        "- NEVER speak dialogue, make decisions, or narrate unsolicited inner feelings on behalf of the protagonist.\n"
        "- Do NOT output <cognition> blocks."
    )


def _format_cast_character_entry(c: CharacterRecord) -> str:
    """Format a single character's static sheet for multi-character or Storyteller Zone 1 prompts."""
    style_prefix = f"  - Style: {', '.join(c.communication_style)}\n" if c.communication_style else ""
    v_lines = style_prefix + "\n".join(f"  - [{v.context}]: {v.snippet}" for v in c.voice_anchors)
    v_lines = v_lines.strip() or "  - None"

    appearance_parts: list[str] = []
    if c.build_and_height:
        appearance_parts.append(f"Build: {c.build_and_height}")
    if c.distinctive_features:
        appearance_parts.append(f"Features: {', '.join(c.distinctive_features)}")
    if c.posture:
        appearance_parts.append(f"Habitual Bearing: {c.posture}")
    if c.modifications:
        seen_features = {f.strip().lower() for f in c.distinctive_features}
        extra_mods = [
            m.strip()
            for m in c.modifications
            if m.strip() and m.strip().lower() not in seen_features
        ]
        if extra_mods:
            appearance_parts.append(f"Cyberware: {', '.join(extra_mods)}")
    if c.mannerisms:
        appearance_parts.append(f"Tells: {', '.join(c.mannerisms)}")
    if c.visual_aesthetic:
        appearance_parts.append(f"Visual Aesthetic: {c.visual_aesthetic}")
    if (
        not appearance_parts
        and c.physical_appearance.strip()
        and c.physical_appearance.strip() != c.character_bio.strip()
    ):
        appearance_parts.append(c.physical_appearance.strip())
    app_text = f"  Appearance: {'; '.join(appearance_parts)}\n" if appearance_parts else ""

    identity_items: list[str] = []
    if c.species and c.species.lower() != "human":
        identity_items.append(f"Species: {c.species}")
    if c.sex:
        identity_items.append(f"Sex: {c.sex}")
    if c.pronouns:
        identity_items.append(f"Pronouns: {c.pronouns}")
    if c.age:
        identity_items.append(f"Age: {c.age}")
    demo_line = f"Demographics: {', '.join(identity_items)}\n" if identity_items else ""
    bio_line = f"Bio: {c.character_bio.strip()}\n" if c.character_bio.strip() else ""

    persona_parts: list[str] = []
    if c.personality_traits:
        persona_parts.append(f"Traits: {', '.join(c.personality_traits)}")
    if c.moral_code:
        persona_parts.append(f"Boundaries: {', '.join(c.moral_code)}")
    if c.quirks_flaws:
        persona_parts.append(f"Quirks & Flaws: {', '.join(c.quirks_flaws)}")
    persona_parts.append(c.core_persona)
    c_persona = " | ".join(persona_parts)

    return (
        f"=== CHARACTER: {c.name} (id='{c.id}') ===\n"
        f"Tagline: {c.tagline}\n"
        f"{demo_line}"
        f"{bio_line}"
        f"{app_text}"
        f"Persona: {c_persona}\n"
        f"Drive: {c.baseline_psyche.core_drive} | Fear: {c.baseline_psyche.core_fear}\n"
        f"Voice & Mannerism Anchors:\n{v_lines}"
    )


def build_zone1_static_system_prompt(
    world: WorldRecord,
    character: CharacterRecord,
    prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    co_present_characters: list[CharacterRecord] | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Zone 1: Strictly static system prompt prefix to guarantee 100% KV-cache hits across turns."""
    style_str = f"Communication Style: {', '.join(character.communication_style)}\n" if character.communication_style else ""
    anchors_str = "\n".join(f"- [{v.context}]: {v.snippet}" for v in character.voice_anchors)
    voice_lines = f"{style_str}{anchors_str}".strip() or "- None"

    appearance_parts: list[str] = []
    if character.build_and_height:
        height_label = "Build & Height" if "," in character.build_and_height else "Height"
        appearance_parts.append(f"- {height_label}: {character.build_and_height}")
    if character.distinctive_features:
        appearance_parts.append(f"- Distinctive Features: {', '.join(character.distinctive_features)}")
    if character.posture:
        appearance_parts.append(f"- Habitual Bearing: {character.posture}")
    if character.mannerisms:
        mannerism_lines = "\n".join(f"  * {m}" for m in character.mannerisms)
        appearance_parts.append(f"- Mannerisms & Behavioral Tells:\n{mannerism_lines}")
    if character.visual_aesthetic:
        appearance_parts.append(f"- Visual Aesthetic: {character.visual_aesthetic}")
    if (
        not appearance_parts
        and character.physical_appearance.strip()
        and character.physical_appearance.strip() != character.character_bio.strip()
    ):
        appearance_parts.append(f"- Overview: {character.physical_appearance.strip()}")

    appearance_line = (
        "Physical Appearance (Immutable Anatomy & Features):\n" + "\n".join(appearance_parts) + "\n"
        if appearance_parts
        else ""
    )

    identity_items: list[str] = []
    if character.species and character.species.lower() != "human":
        identity_items.append(f"Species: {character.species}")
    if character.sex:
        identity_items.append(f"Sex: {character.sex}")
    if character.pronouns:
        identity_items.append(f"Pronouns: {character.pronouns}")
    if character.age:
        identity_items.append(f"Age: {character.age}")
    identity_prefix = f"Demographics: {', '.join(identity_items)}\n" if identity_items else ""
    if character.character_bio.strip():
        identity_prefix += f"Bio: {character.character_bio.strip()}\n"

    persona_parts: list[str] = []
    if character.personality_traits:
        persona_parts.append(f"Traits: {', '.join(character.personality_traits)}")
    if character.moral_code:
        persona_parts.append(f"Boundaries: {', '.join(character.moral_code)}")
    if character.quirks_flaws:
        persona_parts.append(f"Quirks & Flaws: {', '.join(character.quirks_flaws)}")
    persona_parts.append(character.core_persona)
    full_persona = "\n".join(persona_parts)

    tagline_with_identity = f"{character.tagline}\n{identity_prefix}".strip() if identity_prefix else character.tagline
    legacy_appearance_fallback = (
        character.physical_appearance.strip()
        or ", ".join(character.distinctive_features)
        or character.character_bio.strip()
    )

    template = prompt_template or get_default_prompt("actor_zone1_system")
    base = render_template(
        template,
        character_name=character.name,
        world_name=world.name,
        genre=world.global_rules.genre,
        tone=world.global_rules.tone,
        setting_overview=world.global_rules.setting_overview,
        tech_or_magic_rules=world.global_rules.tech_or_magic_rules,
        tagline=tagline_with_identity,
        appearance_section=appearance_line,
        physical_appearance=legacy_appearance_fallback,
        core_persona=full_persona,
        core_drive=character.baseline_psyche.core_drive,
        core_fear=character.baseline_psyche.core_fear,
        voice_lines=voice_lines,
    )
    rendered = base + format_zone1_player_protagonist_block(
        persona_snapshot, subject_character=subject_character
    )
    others = sorted(
        [c for c in (co_present_characters or []) if c.id != character.id],
        key=lambda c: c.id,
    )
    if others:
        co_cast_text = "\n\n".join(_format_cast_character_entry(oc) for oc in others)
        rendered += (
            f"\n\n=== CO-PRESENT CHARACTERS & 1ST-PERSON POV ANCHOR ===\n"
            f"You MUST remain strictly in {character.name}'s 1st-person (\"I\") point of view for the entire response.\n"
            f"Other characters present in the scene:\n{co_cast_text}\n"
            f"- Render co-present characters' spoken dialogue (\"quotes\") and visible physical actions (*italics*) "
            f"strictly as observed externally by {character.name}.\n"
            f"- NEVER shift \"I\" to another character, NEVER narrate another character's unexpressed inner thoughts "
            f"as telepathy, and address the player strictly in 2nd person (\"you\")."
        )
    return rendered


def build_zone1_storyteller_system_prompt(
    world: WorldRecord,
    present_characters: list[CharacterRecord],
    prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Zone 1: Static 3rd-person Storyteller prefix for single- or multi-character scenes.

    Sorts present characters canonically by id to maximize KV-cache reuse across turns.
    """
    if not present_characters:
        return build_zone1_narrator_system_prompt(
            world,
            prompt_template=prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )

    sorted_cast = sorted(present_characters, key=lambda c: c.id)
    cast_section = "\n\n".join(_format_cast_character_entry(c) for c in sorted_cast)
    template = prompt_template or get_default_prompt("actor_zone1_storyteller_system")
    base = render_template(
        template,
        world_name=world.name,
        genre=world.global_rules.genre,
        tone=world.global_rules.tone,
        setting_overview=world.global_rules.setting_overview,
        tech_or_magic_rules=world.global_rules.tech_or_magic_rules,
        cast_section=cast_section,
    )
    return base + format_zone1_player_protagonist_block(
        persona_snapshot, subject_character=subject_character
    )


def build_zone1_ensemble_system_prompt(
    world: WorldRecord,
    present_characters: list[CharacterRecord],
    prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Zone 1: Static prefix for multi-character ensemble prose generation.

    If len(present_characters) == 1: uses standard build_zone1_static_system_prompt.
    If len > 1: delegates to Storyteller Zone 1 builder sorted canonically by character id.
    """
    if len(present_characters) <= 1:
        single_char = present_characters[0] if present_characters else None
        if single_char is None:
            return build_zone1_narrator_system_prompt(
                world,
                prompt_template=prompt_template,
                persona_snapshot=persona_snapshot,
                subject_character=subject_character,
            )
        return build_zone1_static_system_prompt(
            world,
            single_char,
            prompt_template=prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )

    return build_zone1_storyteller_system_prompt(
        world,
        present_characters,
        prompt_template=prompt_template,
        persona_snapshot=persona_snapshot,
        subject_character=subject_character,
    )


def resolve_zone1_system_prompt(
    world: WorldRecord,
    *,
    character: CharacterRecord | None,
    zone_pov_char: CharacterRecord | None,
    present_characters: list[CharacterRecord] | None,
    is_narrator: bool,
    eff_is_solo: bool,
    narrative_voice: NarrativeVoice | None,
    actor_system_prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    subject_character: CharacterRecord | None = None,
) -> str:
    """Select and render the appropriate Zone 1 system prompt for the active turn mode."""
    if is_narrator:
        return build_zone1_narrator_system_prompt(
            world,
            prompt_template=actor_system_prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )
    if eff_is_solo or zone_pov_char is None:
        return build_zone1_solo_system_prompt(
            world,
            prompt_template=actor_system_prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )
    if narrative_voice == "storyteller":
        return build_zone1_storyteller_system_prompt(
            world,
            present_characters or ([zone_pov_char] if zone_pov_char is not None else []),
            prompt_template=actor_system_prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )
    if narrative_voice == "first_person":
        co_present = [c for c in (present_characters or []) if c.id != zone_pov_char.id]
        return build_zone1_static_system_prompt(
            world,
            zone_pov_char,
            prompt_template=actor_system_prompt_template,
            persona_snapshot=persona_snapshot,
            co_present_characters=co_present or None,
            subject_character=subject_character,
        )
    if present_characters and len(present_characters) > 1:
        return build_zone1_ensemble_system_prompt(
            world,
            present_characters,
            prompt_template=actor_system_prompt_template,
            persona_snapshot=persona_snapshot,
            subject_character=subject_character,
        )
    eff_char = character or zone_pov_char
    return build_zone1_static_system_prompt(
        world,
        eff_char,
        prompt_template=actor_system_prompt_template,
        persona_snapshot=persona_snapshot,
        subject_character=subject_character,
    )
