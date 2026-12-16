"""Constrained-JSON AI drafter & multi-genre fallback for Persona autonomous profiles."""

from __future__ import annotations

from collections.abc import Sequence
import logging

from pydantic import BaseModel, Field

from app.config import ModelProfile, settings
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.schemas.affective import infer_temperament_and_worldview_from_text
from app.schemas.character import (
    BaselinePsyche,
    PersonaLoreEntry,
    normalize_bullet_plan,
    normalize_starting_mood,
    sanitize_character_markup,
)
from app.schemas.persona import PersonaAutonomousProfile, has_minimum_autonomous_profile
from app.schemas.world import WorldRecord
from app.wizards.char_gen.inference import (
    infer_dialogue_anchors_and_style,
    infer_moral_code_and_quirks,
)

logger = logging.getLogger("cybercantina.wizards.persona_profile")


class _AutonomousProfileLLMOutput(BaseModel):
    core_persona: str = Field(
        description=(
            "2-4 concise sentences capturing core demeanor, social posture, speech "
            "cadence, and inner priorities when controlled autonomously by AI."
        ),
    )
    communication_style: list[str] = Field(
        description="3-5 short stylistic chips (e.g. 'measured cadence', 'dry sarcasm', 'direct questions').",
    )
    personality_traits: list[str] = Field(
        description="3-5 concise personality adjectives or traits.",
    )
    moral_code: list[str] = Field(
        description="1-3 concrete ethical boundaries or rules of engagement.",
    )
    quirks_flaws: list[str] = Field(
        description="1-3 observable behavioral tells, habits, or blind spots.",
    )
    mood_label: str = Field(
        description="2-4 word baseline emotional disposition (e.g. 'Calmly observant').",
    )
    valence: float = Field(
        description="Baseline affective valence from -1.0 (distressed) to 1.0 (warm/buoyant).",
    )
    arousal: float = Field(
        description="Baseline affective arousal from 0.0 (calm) to 1.0 (wired/tense).",
    )
    core_drive: str = Field(
        description="Primary motivating ambition or survival drive in one crisp sentence.",
    )
    core_fear: str = Field(
        description="Core vulnerability or worst-case fear in one crisp sentence.",
    )
    default_want: str = Field(
        description="Default short-term conversational objective when handed over.",
    )
    default_plan: str = Field(
        description="Default concrete tactical approach for pursuing default_want.",
    )


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


def _build_genre_adaptive_fallback(
    *,
    name: str,
    tagline: str,
    species: str,
    pronouns: str,
    persona_bio: str,
    tags: Sequence[str],
    lore_entries: Sequence[PersonaLoreEntry],
    world: WorldRecord | None,
    existing_profile: PersonaAutonomousProfile | None,
) -> PersonaAutonomousProfile:
    clean_name = (name or "").strip() or "Traveler"
    genre = world.global_rules.genre if world else ""
    context_text = " ".join(
        p
        for p in (
            tagline,
            persona_bio,
            *tags,
            *(f"{ln.title} {ln.content}" for ln in lore_entries),
            genre,
            world.global_rules.setting_overview if world else "",
        )
        if p and p.strip()
    )
    comm_style, _ = infer_dialogue_anchors_and_style(
        clean_name,
        tagline or "wanderer",
        genre=genre,
        rough_notes=context_text,
    )
    moral_code, quirks_flaws = infer_moral_code_and_quirks(
        tagline or "traveler",
        list(tags),
        persona_bio,
        tagline or persona_bio,
    )
    role_bits = [tagline.strip(), persona_bio.strip()]
    summary_seed = " ".join(b for b in role_bits if b)[:280]
    core_persona = (
        f"{clean_name} moves through scenes with steady self-possession, balancing pragmatic observation "
        f"with loyalty to hard-won commitments."
    )
    if summary_seed:
        core_persona = (
            f"{clean_name} carries themselves as someone shaped by their background ({summary_seed}), "
            f"weighing risk carefully before trusting strangers while standing firm once decided."
        )
    if existing_profile is not None and (existing_profile.core_persona or "").strip():
        core_persona = existing_profile.core_persona

    temperament, worldview = infer_temperament_and_worldview_from_text(
        core_persona,
        context_text,
        *moral_code,
        *quirks_flaws,
    )
    base_psyche = existing_profile.baseline_psyche if existing_profile is not None else None
    mood_raw = (base_psyche.mood_label if base_psyche else "") or "Measured and attentive"
    val_raw = base_psyche.valence if base_psyche else 0.05
    ar_raw = base_psyche.arousal if base_psyche else 0.35
    mood_label, valence, arousal = normalize_starting_mood(mood_raw, val_raw, ar_raw)

    traits = (
        list(existing_profile.personality_traits)
        if existing_profile and existing_profile.personality_traits
        else [t.strip() for t in tags if t and t.strip()][:5] or ["observant", "pragmatic", "composed", "guarded"]
    )
    return PersonaAutonomousProfile(
        core_persona=core_persona,
        communication_style=(
            list(existing_profile.communication_style)
            if existing_profile and existing_profile.communication_style
            else comm_style[:5]
        ),
        personality_traits=traits,
        moral_code=(
            list(existing_profile.moral_code)
            if existing_profile and existing_profile.moral_code
            else moral_code[:3]
        ),
        quirks_flaws=(
            list(existing_profile.quirks_flaws)
            if existing_profile and existing_profile.quirks_flaws
            else quirks_flaws[:3]
        ),
        baseline_psyche=BaselinePsyche(
            mood_label=mood_label,
            valence=_clamp(valence, -1.0, 1.0),
            arousal=_clamp(arousal, 0.0, 1.0),
            core_drive=(
                (base_psyche.core_drive if base_psyche else "")
                or f"Protect personal agency and follow through on promises as {clean_name}."
            ),
            core_fear=(
                (base_psyche.core_fear if base_psyche else "")
                or "Being blindsided by misplaced trust or losing hard-won independence."
            ),
            default_want=(
                (base_psyche.default_want if base_psyche else "")
                or "Read the room accurately and protect allies without tipping their hand."
            ),
            default_plan=normalize_bullet_plan(
                (base_psyche.default_plan if base_psyche else "")
                or "Observe first, ask targeted questions, and keep an exit clear."
            ),
            initial_worldview=worldview,
            temperament=temperament,
        ),
    )


async def draft_persona_autonomous_profile(
    *,
    name: str,
    tagline: str = "",
    species: str = "Human",
    pronouns: str = "",
    persona_bio: str = "",
    tags: Sequence[str] = (),
    lore_entries: Sequence[PersonaLoreEntry] = (),
    world: WorldRecord | None = None,
    existing_profile: PersonaAutonomousProfile | None = None,
    director_note: str | None = None,
    witnessed_turn_excerpts: Sequence[str] = (),
    profile: ModelProfile | None = None,
) -> PersonaAutonomousProfile:
    """Draft or refine an AI autonomous profile for a user Persona via constrained JSON."""
    fallback = _build_genre_adaptive_fallback(
        name=name,
        tagline=tagline,
        species=species,
        pronouns=pronouns,
        persona_bio=persona_bio,
        tags=tags,
        lore_entries=lore_entries,
        world=world,
        existing_profile=existing_profile,
    )
    eff_profile = profile or settings.actor_profile
    clean_name = (name or "").strip() or "Traveler"
    world_ctx = (
        f"World: {world.name} ({world.global_rules.genre}; tone: {world.global_rules.tone})\n"
        f"Setting: {world.global_rules.setting_overview}\n"
        if world
        else "Setting: Genre-faithful to the persona details provided below.\n"
    )
    lore_ctx = (
        "\n".join(f"- {ln.title}: {ln.content}" for ln in lore_entries if ln.title or ln.content)
        if lore_entries
        else "None"
    )
    existing_ctx = (
        f"\nExisting Profile Draft to Refine:\n{existing_profile.model_dump_json(indent=2)}\n"
        if existing_profile is not None
        else ""
    )
    note_ctx = f"\nDirector Note: {director_note.strip()}\n" if (director_note or "").strip() else ""
    scenes_ctx = (
        "\nRecent Witnessed Story Excerpts:\n"
        + "\n".join(f"- {s.strip()}" for s in witnessed_turn_excerpts if s and s.strip())
        + "\n"
        if witnessed_turn_excerpts
        else ""
    )

    system_prompt = (
        "You are designing an autonomous AI roleplay profile for a player Persona so they can step into "
        "full NPC control when the user switches viewpoints in a story.\n"
        "Return concise, grounded prose and crisp tag arrays faithful to the persona's genre and concept.\n"
        "Use plain text/Markdown only."
    )
    user_prompt = (
        f"Persona Name: {clean_name}\n"
        f"Tagline: {tagline.strip() or 'None'}\n"
        f"Species / Pronouns: {species.strip() or 'Human'} | {pronouns.strip() or 'unspecified'}\n"
        f"Tags: {', '.join(t for t in tags if t.strip()) or 'None'}\n"
        f"Persona Bio: {persona_bio.strip() or 'None'}\n"
        f"Background Lore:\n{lore_ctx}\n"
        f"{world_ctx}{scenes_ctx}{existing_ctx}{note_ctx}"
    )

    try:
        raw = await llm_client.complete_structured(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            _AutonomousProfileLLMOutput,
            profile=eff_profile,
            max_tokens=1536,
            required_properties=list(_AutonomousProfileLLMOutput.model_fields.keys()),
        )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.allow_offline_fallback:
            raise
        logger.warning(
            "Autonomous profile draft fell back to deterministic profile (%s)",
            type(exc).__name__,
        )
        return fallback

    if not isinstance(raw, _AutonomousProfileLLMOutput):
        return fallback

    clean_core = sanitize_character_markup(raw.core_persona or "") or fallback.core_persona
    clean_style = [
        s for s in (sanitize_character_markup(x, single_line=True) for x in raw.communication_style) if s
    ] or fallback.communication_style
    clean_traits = [
        s for s in (sanitize_character_markup(x, single_line=True) for x in raw.personality_traits) if s
    ] or fallback.personality_traits
    clean_moral = [
        s for s in (sanitize_character_markup(x, single_line=True) for x in raw.moral_code) if s
    ] or fallback.moral_code
    clean_quirks = [
        s for s in (sanitize_character_markup(x, single_line=True) for x in raw.quirks_flaws) if s
    ] or fallback.quirks_flaws

    mood_label, valence, arousal = normalize_starting_mood(
        raw.mood_label or fallback.baseline_psyche.mood_label,
        raw.valence,
        raw.arousal,
    )
    temperament, worldview = infer_temperament_and_worldview_from_text(
        clean_core,
        *clean_traits,
        *clean_moral,
        *clean_quirks,
    )
    built = PersonaAutonomousProfile(
        core_persona=clean_core,
        communication_style=clean_style,
        personality_traits=clean_traits,
        moral_code=clean_moral,
        quirks_flaws=clean_quirks,
        baseline_psyche=BaselinePsyche(
            mood_label=mood_label,
            valence=_clamp(valence, -1.0, 1.0),
            arousal=_clamp(arousal, 0.0, 1.0),
            core_drive=sanitize_character_markup(raw.core_drive or "", single_line=True)
            or fallback.baseline_psyche.core_drive,
            core_fear=sanitize_character_markup(raw.core_fear or "", single_line=True)
            or fallback.baseline_psyche.core_fear,
            default_want=sanitize_character_markup(raw.default_want or "", single_line=True)
            or fallback.baseline_psyche.default_want,
            default_plan=normalize_bullet_plan(raw.default_plan or fallback.baseline_psyche.default_plan),
            initial_worldview=worldview,
            temperament=temperament,
        ),
    )
    return built if has_minimum_autonomous_profile(built) else fallback
