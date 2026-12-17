"""Strict prefix-invariant POV turn rewriter with pre-LLM whisper/cognition/secret sanitization."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import logging

from pydantic import BaseModel, Field, model_validator

from app.config import ModelProfile, settings
from app.engine.context.lore_scope import was_character_present_on_turn
from app.engine.context.prompt_blocks import format_turn_exchange_for_character
from app.engine.llm_client import ContentFilterBlockedError, LLMClient, llm_client
from app.schemas.actor_identity import resolve_turn_pov_actor_id
from app.schemas.character import CharacterRecord, CognitionBlock
from app.schemas.character.items_and_markup import sanitize_character_markup
from app.schemas.pov import (
    POV_REWRITE_PROMPT_VERSION,
    TurnWitnessMode,
    classify_turn_witness_mode,
)
from app.schemas.turn import CampaignStateBundle, TurnNodeRecord
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.pov_rewriter")

_MAX_ANCESTOR_CONTEXT_TURNS = 3
_MAX_POV_PROSE_CHARS = 12000
_MAX_POV_ACTION_SUMMARY_CHARS = 800
_POV_REWRITE_MAX_TOKENS = 2048


def truncate_at_sentence_or_word_boundary(text: str, max_chars: int) -> str:
    """Truncate `text` within `max_chars` at a sentence end or word boundary without mid-word cuts."""
    clean = (text or "").strip()
    if max_chars <= 0:
        return ""
    if len(clean) <= max_chars:
        return clean
    if max_chars == 1:
        return clean[:1]

    min_sentence_end = max(40, max_chars // 2)
    scan_limit = min(len(clean), max_chars)
    for idx in range(scan_limit - 1, -1, -1):
        if clean[idx] not in {".", "!", "?"}:
            continue
        end_idx = idx + 1
        if end_idx < len(clean) and clean[end_idx] in {'"', "'", "”", "’", ")"}:
            if end_idx + 1 <= max_chars:
                end_idx += 1
            else:
                continue
        if end_idx <= max_chars and (end_idx == len(clean) or clean[end_idx].isspace()):
            if end_idx >= min_sentence_end:
                return clean[:end_idx].rstrip()

    prefix = clean[: max_chars - 1]
    last_space = prefix.rfind(" ")
    if last_space >= max(20, max_chars // 3):
        trimmed = prefix[:last_space].rstrip(" ,;:-—–")
        if trimmed:
            return f"{trimmed}…"
    return f"{prefix.rstrip()}…"


class _PovTurnRewriteLLMOutput(BaseModel):
    """Constrained JSON schema emitted by the POV turn rewriter."""

    pov_prose: str = Field(
        description=(
            "Complete narrative prose for this turn rewritten strictly in FIRST PERSON ('I', 'me', "
            "'my', 'myself') from the active viewer character's subjective perspective, containing "
            "all witnessed spoken dialogue, physical actions, and sensory detail without undisclosed "
            "spoilers or invented events (never move scene narration into `pov_action_summary` and "
            "leave only a short fragment here)."
        )
    )
    pov_action_summary: str = Field(
        description=(
            "One or two concise FIRST-PERSON sentences (using 'I' / 'me' / 'my') summarizing the "
            "viewer character's action or stance for the turn header—never a full retelling of "
            "the scene or dialogue, which belong in `pov_prose`, and never third person."
        )
    )

    @model_validator(mode="after")
    def _sanitize_output(self) -> _PovTurnRewriteLLMOutput:
        self.pov_prose = sanitize_character_markup(
            self.pov_prose or "",
            preserve_italics=True,
        )[:_MAX_POV_PROSE_CHARS]
        self.pov_action_summary = truncate_at_sentence_or_word_boundary(
            sanitize_character_markup(
                self.pov_action_summary or "",
                single_line=True,
            ),
            _MAX_POV_ACTION_SUMMARY_CHARS,
        )
        return self


@dataclass(frozen=True)
class SanitizedPovTurnInput:
    """Strictly witness-scoped, spoiler-sanitized packet sent to the POV Rewriter."""

    witness_mode: TurnWitnessMode
    viewer_actor_id: str
    viewer_name: str
    viewer_pronouns: str
    viewer_core_persona: str
    viewer_communication_style: tuple[str, ...]
    original_pov_name: str
    speaker_label: str
    location_name: str
    world_timestamp: str
    visible_user_message: str
    visible_scene_prose: str
    is_remote_only_recap: bool
    viewer_cognition: CognitionBlock | None
    viewer_roll_outcome: str | None
    viewer_known_disclosures: tuple[str, ...]
    recent_witnessed_ancestors: tuple[str, ...]


@dataclass(frozen=True)
class PovTurnRewriteResult:
    """Output produced by `rewrite_turn_for_pov` ready for `turn_pov_views` persistence."""

    witness_mode: TurnWitnessMode
    pov_prose: str | None
    pov_action_summary: str | None
    model_name: str | None
    prompt_version: int = POV_REWRITE_PROMPT_VERSION


def _resolve_actor_label_and_voice(
    bundle: CampaignStateBundle,
    actor_id: str | None,
) -> tuple[str, str, str, tuple[str, ...]]:
    """Return `(name, pronouns, core_persona, comm_style)` for `actor_id`."""
    clean_id = (actor_id or "").strip()
    persona_char_id = bundle.campaign.persona_character_id
    snap = bundle.campaign.persona_snapshot
    if clean_id and persona_char_id and clean_id == persona_char_id and snap is not None:
        auto = snap.autonomous_profile
        core = auto.core_persona.strip() if auto and auto.core_persona else ""
        style = tuple(auto.communication_style) if auto and auto.communication_style else ()
        return (
            snap.name.strip() or "Protagonist",
            (snap.pronouns or "").strip(),
            core or (snap.persona_bio or "").strip()[:320],
            style,
        )
    rec = bundle.character_records.get(clean_id) if clean_id else None
    if rec is not None:
        return (
            rec.name.strip() or clean_id or "Companion",
            (rec.pronouns or "").strip(),
            (rec.core_persona or "").strip()[:320],
            tuple(rec.communication_style or ()),
        )
    return (clean_id or "Companion", "", "", ())


def _resolve_location_label(bundle: CampaignStateBundle, location_id: str | None) -> str:
    if not location_id:
        return ""
    for loc in bundle.visible_locations:
        if loc.id == location_id:
            return loc.name
    if bundle.active_location and bundle.active_location.id == location_id:
        return bundle.active_location.name
    return ""


def _build_name_map(bundle: CampaignStateBundle) -> dict[str, str]:
    names: dict[str, str] = {cid: rec.name for cid, rec in bundle.character_records.items()}
    if bundle.campaign.persona_character_id and bundle.campaign.persona_snapshot is not None:
        names.setdefault(
            bundle.campaign.persona_character_id,
            bundle.campaign.persona_snapshot.name,
        )
    return names


def _format_viewer_known_disclosures(
    bundle: CampaignStateBundle,
    turn: TurnNodeRecord,
    viewer_actor_id: str,
    name_map: dict[str, str],
) -> tuple[str, ...]:
    viewer_state = (turn.character_states or {}).get(viewer_actor_id)
    if viewer_state is None or not viewer_state.actor_disclosures:
        return ()
    out: list[str] = []
    for subject_id, keys in sorted(viewer_state.actor_disclosures.items()):
        clean_keys = [k for k in keys if str(k).strip()]
        if not clean_keys:
            continue
        subj_name = name_map.get(subject_id) or subject_id
        out.append(f"{subj_name}: {', '.join(clean_keys[:6])}")
    return tuple(out)


def _format_viewer_own_roll(turn: TurnNodeRecord, viewer_actor_id: str) -> str | None:
    """Return ONLY viewer_actor_id's own non-secret roll outcome; never expose other or secret rolls."""
    pre = turn.pre_turn
    if pre is None or not pre.character_rolls:
        return None
    own_roll = pre.character_rolls.get(viewer_actor_id)
    if own_roll is None or getattr(own_roll, "is_choice_gate", False):
        return None
    skill = (own_roll.skill_or_approach or "Attempt").strip()
    tier = (own_roll.outcome_tier or "").strip()
    return f"{skill}: {tier}" if tier else skill


def sanitize_turn_for_pov_rewriter(
    bundle: CampaignStateBundle,
    turn: TurnNodeRecord,
    *,
    viewer_actor_id: str,
    ancestor_turns: Sequence[TurnNodeRecord] = (),
) -> SanitizedPovTurnInput:
    """Build a spoiler-free, prefix-invariant rewrite packet for `(turn, viewer_actor_id)`."""
    clean_viewer = (viewer_actor_id or "").strip()
    persona_char_id = getattr(bundle.campaign, "persona_character_id", None)
    witness_mode = classify_turn_witness_mode(
        turn, clean_viewer, persona_character_id=persona_char_id
    )
    viewer_name, viewer_pronouns, viewer_core, viewer_style = _resolve_actor_label_and_voice(
        bundle, clean_viewer
    )
    orig_pov_id = resolve_turn_pov_actor_id(
        turn.pov_actor_id,
        persona_character_id=bundle.campaign.persona_character_id,
    )
    orig_pov_name, _, _, _ = _resolve_actor_label_and_voice(bundle, orig_pov_id)
    name_map = _build_name_map(bundle)
    roster: list[CharacterRecord] = list(bundle.character_records.values())

    vis_user, vis_prose, speaker_label, is_remote_recap = format_turn_exchange_for_character(
        turn,
        target_character_id=clean_viewer,
        whisper_roster=roster,
        character_name_map=name_map,
        was_present_fn=was_character_present_on_turn,
    )

    raw_cog = (turn.cognitions or {}).get(clean_viewer)
    viewer_cog = raw_cog if (raw_cog is not None and not raw_cog.skipped) else None

    # Strictly filter ancestor history to turns BEFORE `turn` witnessed by `clean_viewer`
    # so sibling/descendant turns and unwitnessed/private exchanges never leak.
    prefix_candidates = sorted(
        (
            a
            for a in ancestor_turns
            if a.id != turn.id
            and a.depth_index < turn.depth_index
            and classify_turn_witness_mode(
                a, clean_viewer, persona_character_id=persona_char_id
            )
            != "unwitnessed"
        ),
        key=lambda a: (a.depth_index, a.id),
    )
    ancestor_lines: list[str] = []
    for anc in prefix_candidates[-_MAX_ANCESTOR_CONTEXT_TURNS:]:
        anc_user, anc_prose, anc_speaker, _ = format_turn_exchange_for_character(
            anc,
            target_character_id=clean_viewer,
            whisper_roster=roster,
            character_name_map=name_map,
            was_present_fn=was_character_present_on_turn,
        )
        user_snip = sanitize_character_markup(anc_user, single_line=True)[:180]
        prose_snip = sanitize_character_markup(anc_prose, single_line=True)[:280]
        line = f"Turn {anc.depth_index} ({anc_speaker}):"
        if user_snip:
            line += f" {user_snip} ->"
        if prose_snip:
            line += f" {prose_snip}"
        ancestor_lines.append(line)

    loc_name = _resolve_location_label(
        bundle,
        getattr(turn.world_snapshot, "active_location_id", None),
    )
    timestamp = (getattr(turn.world_snapshot, "world_timestamp", "") or "").strip()

    return SanitizedPovTurnInput(
        witness_mode=witness_mode,
        viewer_actor_id=clean_viewer,
        viewer_name=viewer_name,
        viewer_pronouns=viewer_pronouns,
        viewer_core_persona=viewer_core,
        viewer_communication_style=viewer_style,
        original_pov_name=orig_pov_name,
        speaker_label=speaker_label,
        location_name=loc_name,
        world_timestamp=timestamp,
        visible_user_message=sanitize_character_markup(vis_user, preserve_italics=True),
        visible_scene_prose=sanitize_character_markup(vis_prose, preserve_italics=True),
        is_remote_only_recap=is_remote_recap,
        viewer_cognition=viewer_cog,
        viewer_roll_outcome=_format_viewer_own_roll(turn, clean_viewer),
        viewer_known_disclosures=_format_viewer_known_disclosures(
            bundle, turn, clean_viewer, name_map
        ),
        recent_witnessed_ancestors=tuple(ancestor_lines),
    )


def build_offline_pov_turn_rewrite(packet: SanitizedPovTurnInput) -> tuple[str, str]:
    """Deterministically reframe sanitized scene context from `viewer_name`'s first-person perspective."""
    if packet.is_remote_only_recap:
        prose = packet.visible_scene_prose or (
            "I received a brief remote transmission."
        )
        summary = "I handled a remote exchange."
        return prose, truncate_at_sentence_or_word_boundary(
            summary, _MAX_POV_ACTION_SUMMARY_CHARS
        )

    body_parts: list[str] = []
    if packet.visible_user_message:
        body_parts.append(f"{packet.original_pov_name}: {packet.visible_user_message}")
    if packet.visible_scene_prose:
        body_parts.append(packet.visible_scene_prose)
    if packet.viewer_cognition is not None:
        feeling = (packet.viewer_cognition.feeling or "").strip()
        if feeling:
            body_parts.append(f"*{feeling}*")

    prose = "\n\n".join(p for p in body_parts if p.strip()).strip()
    if not prose:
        prose = f"I observed the moment unfold at {packet.location_name or 'the scene'}."

    first_sentence = ""
    for line in (packet.visible_scene_prose or prose).splitlines():
        clean = line.strip().strip("*- ")
        if clean:
            dot = clean.find(".")
            first_sentence = clean[: dot + 1] if 15 <= dot <= 180 else clean[:180]
            break
    summary = (
        f"As I witnessed it: {first_sentence}"
        if first_sentence
        else f"I witnessed the exchange with {packet.original_pov_name}."
    )
    return prose[:_MAX_POV_PROSE_CHARS], truncate_at_sentence_or_word_boundary(
        summary, _MAX_POV_ACTION_SUMMARY_CHARS
    )


def _build_rewriter_messages(packet: SanitizedPovTurnInput) -> list[dict[str, str]]:
    pronoun_hint = f" ({packet.viewer_pronouns})" if packet.viewer_pronouns else ""
    style_hint = ", ".join(packet.viewer_communication_style) or "Natural, grounded"
    system_prompt = (
        "You are a narrative perspective adapter for an interactive roleplay chronicle.\n"
        f"You are writing AS {packet.viewer_name}{pronoun_hint} in FIRST PERSON ('I', 'me', 'my', "
        "'myself'). Rewrite BOTH `pov_prose` and `pov_action_summary` strictly from "
        f"{packet.viewer_name}'s first-person subjective viewpoint.\n\n"
        "=== STRICT VOICE, EPISTEMIC & CONTINUITY RULES ===\n"
        f"- Mandatory first-person self-reference: refer to {packet.viewer_name} ONLY as 'I' / 'me' / "
        f"'my' / 'myself' in all narration and action summaries (e.g., 'I exit Room 101 and pause "
        f"by the staircase', NEVER '{packet.viewer_name} exits...' and NEVER 'she'/'he'/'they' for "
        f"yourself). Only keep '{packet.viewer_name}' or 'you' inside verbatim quoted speech spoken by "
        "other characters.\n"
        f"- Observe others externally: refer to {packet.original_pov_name} and every other character "
        "in third person as observed by me, without narrating their private unvoiced thoughts.\n"
        "- Preserve canon fidelity: keep all witnessed spoken dialogue, physical actions, spatial "
        "details, and sensory cues faithfully consistent with the scene.\n"
        "- Strict spoiler firewall: depict ONLY what I personally perceived, heard, deduced, or felt. "
        "Never invent hidden thoughts for other characters, reveal unshown dice/DCs, or leak events "
        "outside this scene.\n"
        "- Keep prose vivid and concise (Markdown, *italics* for emphasis/thought, no HTML tags, "
        "no out-of-character turn numbers or mechanics).\n"
        "- Field roles: put the complete first-person scene narration, actions, and witnessed "
        "dialogue in `pov_prose`; keep `pov_action_summary` to 1-2 brief first-person sentences "
        "summarizing my action or stance for the turn header (never put scene narration in "
        "`pov_action_summary` and leave `pov_prose` as a fragment)."
    )

    cog_block = "None recorded."
    if packet.viewer_cognition is not None:
        cog_parts = [
            f"Feeling: {packet.viewer_cognition.feeling}" if packet.viewer_cognition.feeling else "",
            f"Recalled Cue: {packet.viewer_cognition.recall}" if packet.viewer_cognition.recall else "",
            f"Immediate Want: {packet.viewer_cognition.want}" if packet.viewer_cognition.want else "",
            f"Intent / Plan: {packet.viewer_cognition.plan}" if packet.viewer_cognition.plan else "",
        ]
        cog_block = "\n".join(p for p in cog_parts if p) or "None recorded."

    ancestor_block = "\n".join(packet.recent_witnessed_ancestors) or "None."
    disclosures_block = (
        "\n".join(f"- {d}" for d in packet.viewer_known_disclosures)
        if packet.viewer_known_disclosures
        else "None."
    )
    header_bits = [f"Viewer Character: {packet.viewer_name}{pronoun_hint}"]
    if packet.viewer_core_persona:
        header_bits.append(f"Viewer Demeanor: {packet.viewer_core_persona}")
    header_bits.append(f"Viewer Voice Style: {style_hint}")
    if packet.location_name:
        header_bits.append(f"Scene Location: {packet.location_name}")
    if packet.world_timestamp:
        header_bits.append(f"Timestamp: {packet.world_timestamp}")
    if packet.viewer_roll_outcome:
        header_bits.append(f"Viewer Check Outcome: {packet.viewer_roll_outcome}")

    user_parts = [
        "\n".join(header_bits),
        f"Recent Witnessed Context (before this turn):\n{ancestor_block}",
        f"{packet.viewer_name}'s Inner State on This Turn:\n{cog_block}",
        f"Secrets Already Known to {packet.viewer_name}:\n{disclosures_block}",
        "=== WITNESSED EXCHANGE TO REWRITE ===",
    ]
    if packet.visible_user_message:
        user_parts.append(f"[{packet.original_pov_name} Action/Speech]\n{packet.visible_user_message}")
    user_parts.append(
        f"[{packet.speaker_label} / Scene Prose]\n"
        f"{packet.visible_scene_prose or 'The exchange passes quietly.'}"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


async def rewrite_turn_for_pov(
    bundle: CampaignStateBundle,
    turn: TurnNodeRecord,
    *,
    viewer_actor_id: str,
    ancestor_turns: Sequence[TurnNodeRecord] = (),
    profile: ModelProfile | None = None,
    llm: LLMClient | None = None,
) -> PovTurnRewriteResult:
    """Project `turn` for `viewer_actor_id` with zero LLM cost on native/unwitnessed turns."""
    clean_viewer = (viewer_actor_id or "").strip()
    witness_mode = classify_turn_witness_mode(
        turn,
        clean_viewer,
        persona_character_id=getattr(bundle.campaign, "persona_character_id", None),
    )
    if witness_mode in ("native", "unwitnessed"):
        return PovTurnRewriteResult(
            witness_mode=witness_mode,
            pov_prose=None,
            pov_action_summary=None,
            model_name=None,
            prompt_version=POV_REWRITE_PROMPT_VERSION,
        )

    packet = sanitize_turn_for_pov_rewriter(
        bundle,
        turn,
        viewer_actor_id=clean_viewer,
        ancestor_turns=ancestor_turns,
    )
    eff_profile = profile or settings.actor_profile
    model_name = (
        getattr(eff_profile, "model", None) or getattr(eff_profile, "model_name", None) or None
    )
    client = llm or llm_client
    messages = _build_rewriter_messages(packet)

    try:
        raw = await client.complete_structured(
            messages,
            _PovTurnRewriteLLMOutput,
            profile=eff_profile,
            max_tokens=_POV_REWRITE_MAX_TOKENS,
            required_properties=list(_PovTurnRewriteLLMOutput.model_fields.keys()),
        )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.allow_offline_fallback:
            raise
        logger.warning(
            "POV turn rewrite fell back deterministically for turn '%s' (%s)",
            sanitize_log_value(turn.id),
            sanitize_log_value(type(exc).__name__),
        )
        fb_prose, fb_summary = build_offline_pov_turn_rewrite(packet)
        return PovTurnRewriteResult(
            witness_mode="witnessed",
            pov_prose=fb_prose,
            pov_action_summary=fb_summary,
            model_name=model_name,
            prompt_version=POV_REWRITE_PROMPT_VERSION,
        )

    if not isinstance(raw, _PovTurnRewriteLLMOutput) or not raw.pov_prose.strip():
        fb_prose, fb_summary = build_offline_pov_turn_rewrite(packet)
        return PovTurnRewriteResult(
            witness_mode="witnessed",
            pov_prose=fb_prose,
            pov_action_summary=fb_summary,
            model_name=model_name,
            prompt_version=POV_REWRITE_PROMPT_VERSION,
        )

    summary = raw.pov_action_summary.strip()
    if not summary:
        _, summary = build_offline_pov_turn_rewrite(packet)

    return PovTurnRewriteResult(
        witness_mode="witnessed",
        pov_prose=raw.pov_prose.strip(),
        pov_action_summary=truncate_at_sentence_or_word_boundary(
            summary, _MAX_POV_ACTION_SUMMARY_CHARS
        ),
        model_name=model_name,
        prompt_version=POV_REWRITE_PROMPT_VERSION,
    )
