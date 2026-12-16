"""CARE-v1 one-shot POV handover synthesis, stateless note refinement, and caching keys."""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import json
import logging

from pydantic import BaseModel, Field

from app.config import ModelProfile, settings
from app.engine.context.lore_scope import did_character_witness_turn
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.mentions import filter_user_message_for_character
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    normalize_bullet_plan,
    normalize_starting_mood,
)
from app.schemas.pov import PovHandoverBondDraft, PovHandoverDraft
from app.schemas.turn import CampaignStateBundle, TurnNodeRecord

logger = logging.getLogger("cybercantina.engine.pov_handover")


class _HandoverBondLLMOutput(BaseModel):
    target_actor_id: str = Field(description="Exact character_id of an eligible met cast member.")
    warmth: float = Field(description="Warmth (-1.0 hostile to 1.0 deeply affectionate).")
    trust: float = Field(description="Trust (-1.0 suspicious to 1.0 complete trust).")
    respect: float = Field(description="Respect (-1.0 contempt to 1.0 deep admiration).")
    grievance: float = Field(description="Unresolved grievance (0.0 none to 1.0 intense grudge).")
    obligation: float = Field(description="Perceived debt/duty (-1.0 owed to 1.0 indebted).")
    relationship_note: str = Field(description="Crisp 1-sentence bond summary grounded in witnessed scenes.")


class _HandoverSynthesisLLMOutput(BaseModel):
    mood_label: str = Field(description="2-4 word current emotional disposition.")
    valence: float = Field(description="Current emotional valence (-1.0 to 1.0).")
    arousal: float = Field(description="Current emotional arousal (0.0 calm to 1.0 tense/wired).")
    active_want: str = Field(description="Concrete immediate goal this character wants next.")
    active_plan: str = Field(description="Brief bulleted or single-sentence practical plan for pursuing active_want.")
    bonds: list[_HandoverBondLLMOutput] = Field(
        description="Updated relationship bond states for known met cast members."
    )


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def resolve_outgoing_actor_identity(
    bundle: CampaignStateBundle,
    *,
    outgoing_actor_id: str,
) -> tuple[str, str, BaselinePsyche, list[str], str]:
    """Return `(name, persona_text, baseline_psyche, comm_style, profile_fingerprint)` for outgoing actor."""
    char_rec = bundle.character_records.get(outgoing_actor_id)
    persona_snap = bundle.campaign.persona_snapshot
    if (
        bundle.campaign.persona_character_id
        and outgoing_actor_id == bundle.campaign.persona_character_id
        and persona_snap is not None
    ):
        ap = persona_snap.autonomous_profile
        psyche = (
            ap.baseline_psyche
            if ap is not None
            else (char_rec.baseline_psyche if char_rec is not None else BaselinePsyche(
                mood_label="Measured and attentive",
                valence=0.05,
                arousal=0.35,
                core_drive="Maintain agency and protect commitments.",
                core_fear="Being caught off-guard.",
                default_want="Assess the situation carefully.",
                default_plan="Observe first and speak with care.",
            ))
        )
        core = (ap.core_persona if ap is not None else "") or (
            char_rec.core_persona if char_rec is not None else persona_snap.persona_bio
        )
        style = (
            list(ap.communication_style)
            if ap is not None and ap.communication_style
            else (list(char_rec.communication_style) if char_rec else [])
        )
        fp = json.dumps(
            {
                "core": core,
                "style": style,
                "psyche": psyche.model_dump(),
            },
            sort_keys=True,
        )
        return persona_snap.name, core, psyche, style, fp

    if char_rec is not None:
        fp = json.dumps(
            {
                "core": char_rec.core_persona,
                "style": char_rec.communication_style,
                "psyche": char_rec.baseline_psyche.model_dump(),
            },
            sort_keys=True,
        )
        return (
            char_rec.name,
            char_rec.core_persona,
            char_rec.baseline_psyche,
            list(char_rec.communication_style),
            fp,
        )

    fallback_psyche = BaselinePsyche(
        mood_label="Measured",
        valence=0.0,
        arousal=0.35,
        core_drive="Survive and follow through on commitments.",
        core_fear="Losing allies or agency.",
        default_want="Observe the scene carefully.",
        default_plan="Stay alert and adapt.",
    )
    return outgoing_actor_id, "", fallback_psyche, [], "{}"


def _format_witnessed_turn_for_actor(
    turn: TurnNodeRecord,
    outgoing_actor_id: str,
    campaign_characters: Sequence[CharacterRecord] = (),
) -> str:
    # Redact private whispers aimed at other characters when a different POV authored the turn.
    raw_user_message = (turn.user_message or "").strip()
    if raw_user_message and turn.pov_actor_id != outgoing_actor_id and campaign_characters:
        remote_ids = set(getattr(turn.pre_turn, "remote_comms_character_ids", None) or ()) or None
        raw_user_message = filter_user_message_for_character(
            raw_user_message,
            target_character_id=outgoing_actor_id,
            campaign_characters=list(campaign_characters),
            remote_character_ids=remote_ids,
        )
    user_line = raw_user_message.strip()[:320]
    prose_line = (turn.raw_prose or "").strip()[:480]
    action_part = f"[Player/Action] {user_line} -> " if user_line else ""
    return f"Turn {turn.depth_index}: {action_part}[Scene] {prose_line}"


def collect_witnessed_handover_context(
    bundle: CampaignStateBundle,
    *,
    outgoing_actor_id: str,
    target_turn: TurnNodeRecord | None = None,
) -> tuple[list[TurnNodeRecord], list[tuple[str, CharacterRecord]], CharacterStateSnapshot | None]:
    """Collect witnessed turns since last handover and Player-Mode met bond targets."""
    turns = list(bundle.active_branch_turns or ())
    if target_turn is not None:
        cutoff_idx = next((i for i, t in enumerate(turns) if t.id == target_turn.id), len(turns) - 1)
        turns = turns[: cutoff_idx + 1]
    leaf = turns[-1] if turns else target_turn
    states = leaf.character_states if leaf is not None else bundle.character_states
    out_state = states.get(outgoing_actor_id)
    seeded_tid = out_state.handover_seeded_at_turn_id if out_state is not None else None

    start_idx = 0
    if seeded_tid:
        match_idx = next((i for i, t in enumerate(turns) if t.id == seeded_tid), None)
        if match_idx is not None:
            start_idx = match_idx + 1
    window_turns = turns[start_idx:]

    witnessed: list[TurnNodeRecord] = []
    for t in window_turns:
        if t.pov_actor_id == outgoing_actor_id or did_character_witness_turn(
            t, outgoing_actor_id, join_meta=out_state.join_meta if out_state is not None else None
        ):
            witnessed.append(t)

    met_ids = set(out_state.discovered_state.met_character_ids) if out_state is not None else set()
    existing_rel_ids = set(out_state.care_state.relations.keys()) if (out_state and out_state.care_state) else set()
    existing_note_ids = set((out_state.relationship_notes or {}).keys()) if out_state else set()
    allowed_ids = met_ids | existing_rel_ids | existing_note_ids

    bond_targets: list[tuple[str, CharacterRecord]] = []
    for cid, rec in bundle.character_records.items():
        if cid == outgoing_actor_id or rec.pending_deletion:
            continue
        if cid in allowed_ids or cid in bundle.present_character_ids:
            bond_targets.append((cid, rec))
    return witnessed, bond_targets, out_state


def compute_handover_source_hash(
    *,
    outgoing_actor_id: str,
    turn_id: str,
    profile_fingerprint: str,
    witnessed_turns: Sequence[TurnNodeRecord],
    bond_target_ids: Sequence[str],
) -> str:
    """Compute target-independent cache key hash for `(turn_id, outgoing_actor_id)`."""
    payload = {
        "turn_id": turn_id,
        "outgoing_actor_id": outgoing_actor_id,
        "profile_fp": profile_fingerprint,
        "witnessed_turn_ids": [t.id for t in witnessed_turns],
        "bond_targets": sorted(bond_target_ids),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def build_fallback_handover_draft(
    *,
    baseline: BaselinePsyche,
    out_state: CharacterStateSnapshot | None,
    bond_targets: Sequence[tuple[str, CharacterRecord]],
) -> PovHandoverDraft:
    """Build deterministic CARE handover draft preserving existing relations and baseline goals."""
    prior_care = out_state.care_state if out_state is not None else None
    mood_raw = (out_state.mood_label if out_state and out_state.mood_label.strip() else baseline.mood_label) or "Composed"
    val_raw = out_state.valence if out_state is not None else baseline.valence
    ar_raw = out_state.arousal if out_state is not None else baseline.arousal
    mood_label, valence, arousal = normalize_starting_mood(mood_raw, val_raw, ar_raw)

    notes = dict(out_state.relationship_notes or {}) if out_state is not None else {}
    bonds: list[PovHandoverBondDraft] = []
    for tid, rec in bond_targets:
        edge = prior_care.relations.get(tid) if prior_care is not None else None
        note = (edge.episodic_note if edge and edge.episodic_note else notes.get(tid, "")).strip()
        bonds.append(
            PovHandoverBondDraft(
                target_actor_id=tid,
                target_name=rec.name,
                warmth=_clamp(edge.warmth if edge else 0.0, -1.0, 1.0),
                trust=_clamp(edge.trust if edge else 0.0, -1.0, 1.0),
                respect=_clamp(edge.respect if edge else 0.0, -1.0, 1.0),
                grievance=_clamp(edge.grievance if edge else 0.0, 0.0, 1.0),
                obligation=_clamp(edge.obligation if edge else 0.0, -1.0, 1.0),
                relationship_note=note[:240],
            )
        )
    want = (out_state.active_want if out_state and out_state.active_want.strip() else baseline.default_want) or "Assess surroundings"
    plan = (out_state.active_plan if out_state and out_state.active_plan.strip() else baseline.default_plan) or "Stay observant"
    return PovHandoverDraft(
        mood_label=mood_label,
        valence=_clamp(valence, -1.0, 1.0),
        arousal=_clamp(arousal, 0.0, 1.0),
        active_want=want[:500],
        active_plan=normalize_bullet_plan(plan)[:500],
        bonds=bonds,
        autonomy_stance=out_state.autonomy_stance if out_state is not None else "autonomous",
    )


def _merge_llm_handover_output(
    raw: _HandoverSynthesisLLMOutput,
    *,
    fallback: PovHandoverDraft,
    bond_targets: Sequence[tuple[str, CharacterRecord]],
) -> PovHandoverDraft:
    target_map = {tid: rec.name for tid, rec in bond_targets}
    fallback_bonds = {b.target_actor_id: b for b in fallback.bonds}
    merged_bonds: list[PovHandoverBondDraft] = []
    seen: set[str] = set()
    for b in raw.bonds:
        tid = str(b.target_actor_id or "").strip()
        if tid not in target_map or tid in seen:
            continue
        seen.add(tid)
        merged_bonds.append(
            PovHandoverBondDraft(
                target_actor_id=tid,
                target_name=target_map[tid],
                warmth=_clamp(b.warmth, -1.0, 1.0),
                trust=_clamp(b.trust, -1.0, 1.0),
                respect=_clamp(b.respect, -1.0, 1.0),
                grievance=_clamp(b.grievance, 0.0, 1.0),
                obligation=_clamp(b.obligation, -1.0, 1.0),
                relationship_note=(b.relationship_note or "").strip()[:240],
            )
        )
    for tid, fb in fallback_bonds.items():
        if tid not in seen:
            merged_bonds.append(fb)

    mood_label, valence, arousal = normalize_starting_mood(
        raw.mood_label or fallback.mood_label,
        raw.valence,
        raw.arousal,
    )
    return PovHandoverDraft(
        mood_label=mood_label,
        valence=_clamp(valence, -1.0, 1.0),
        arousal=_clamp(arousal, 0.0, 1.0),
        active_want=(raw.active_want or "").strip()[:500] or fallback.active_want,
        active_plan=normalize_bullet_plan(raw.active_plan or fallback.active_plan)[:500],
        bonds=merged_bonds,
        autonomy_stance=fallback.autonomy_stance,
    )


async def synthesize_handover_draft(
    bundle: CampaignStateBundle,
    *,
    outgoing_actor_id: str,
    target_turn: TurnNodeRecord | None = None,
    profile: ModelProfile | None = None,
) -> tuple[PovHandoverDraft, str, str]:
    """Synthesize target-independent CARE handover state over witnessed history since takeover."""
    leaf = target_turn or (bundle.active_branch_turns[-1] if bundle.active_branch_turns else None)
    turn_id = leaf.id if leaf is not None else (bundle.campaign.active_leaf_turn_id or "")
    name, core_persona, baseline, comm_style, fp = resolve_outgoing_actor_identity(
        bundle, outgoing_actor_id=outgoing_actor_id
    )
    witnessed, bond_targets, out_state = collect_witnessed_handover_context(
        bundle, outgoing_actor_id=outgoing_actor_id, target_turn=leaf
    )
    source_hash = compute_handover_source_hash(
        outgoing_actor_id=outgoing_actor_id,
        turn_id=turn_id,
        profile_fingerprint=fp,
        witnessed_turns=witnessed,
        bond_target_ids=[tid for tid, _ in bond_targets],
    )
    fallback = build_fallback_handover_draft(
        baseline=baseline, out_state=out_state, bond_targets=bond_targets
    )
    eff_profile = profile or settings.clerk_profile
    model_name = getattr(eff_profile, "model", "") or getattr(eff_profile, "model_name", "") or ""
    if not witnessed and not bond_targets:
        return fallback, source_hash, model_name

    all_characters = list(bundle.character_records.values())
    recent_excerpts = "\n".join(
        _format_witnessed_turn_for_actor(t, outgoing_actor_id, all_characters)
        for t in witnessed[-12:]
    )
    targets_desc = "\n".join(
        f"- {tid} ({rec.name}): {rec.tagline or 'Cast member'}"
        for tid, rec in bond_targets
    ) or "None"
    system_prompt = (
        "You are an affective narrative state synthesizer preparing a former player-controlled character "
        "for autonomous AI roleplay continuity.\n"
        "Synthesize their current emotional state, immediate want/plan, and updated relational bonds ONLY "
        "from the witnessed scenes and character profile provided below."
    )
    user_prompt = (
        f"Outgoing Character: {name} (id='{outgoing_actor_id}')\n"
        f"Core Demeanor: {core_persona or 'Balanced and observant'}\n"
        f"Communication Style: {', '.join(comm_style) or 'Natural'}\n"
        f"Baseline Drive: {baseline.core_drive} | Fear: {baseline.core_fear}\n\n"
        f"Known Met Cast Targets (only output bonds for IDs in this list):\n{targets_desc}\n\n"
        f"Recent Witnessed Scenes:\n{recent_excerpts or 'No new witnessed scenes yet.'}"
    )

    try:
        raw = await llm_client.complete_structured(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            _HandoverSynthesisLLMOutput,
            profile=eff_profile,
            max_tokens=1536,
            required_properties=list(_HandoverSynthesisLLMOutput.model_fields.keys()),
        )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.allow_offline_fallback:
            raise
        logger.warning(
            "POV handover synthesis fell back deterministically (%s)",
            type(exc).__name__,
        )
        return fallback, source_hash, model_name

    if not isinstance(raw, _HandoverSynthesisLLMOutput):
        return fallback, source_hash, model_name
    return _merge_llm_handover_output(raw, fallback=fallback, bond_targets=bond_targets), source_hash, model_name


async def refine_handover_draft_with_note(
    bundle: CampaignStateBundle,
    *,
    outgoing_actor_id: str,
    current_draft: PovHandoverDraft,
    director_note: str,
    profile: ModelProfile | None = None,
) -> PovHandoverDraft:
    """Statelessly refine an outgoing handover draft in-place from a user director note."""
    name, core_persona, baseline, _, _ = resolve_outgoing_actor_identity(
        bundle, outgoing_actor_id=outgoing_actor_id
    )
    witnessed, bond_targets, _ = collect_witnessed_handover_context(
        bundle, outgoing_actor_id=outgoing_actor_id
    )
    all_characters = list(bundle.character_records.values())
    excerpts = "\n".join(
        _format_witnessed_turn_for_actor(t, outgoing_actor_id, all_characters)
        for t in witnessed[-6:]
    )
    eff_profile = profile or settings.clerk_profile
    system_prompt = (
        "You are an editor refining an editable character handover draft according to the director's note.\n"
        "Preserve untouched fields unless the director note asks to revise them; keep all target_actor_id keys intact."
    )
    user_prompt = (
        f"Character: {name} | Demeanor: {core_persona} | Drive: {baseline.core_drive}\n"
        f"Recent Witnessed Context:\n{excerpts or 'None'}\n\n"
        f"Current Handover Draft JSON:\n{current_draft.model_dump_json(indent=2)}\n\n"
        f"Director Note:\n{director_note.strip()}"
    )
    try:
        raw = await llm_client.complete_structured(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            _HandoverSynthesisLLMOutput,
            profile=eff_profile,
            max_tokens=1536,
            required_properties=list(_HandoverSynthesisLLMOutput.model_fields.keys()),
        )
    except ContentFilterBlockedError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not settings.allow_offline_fallback:
            raise
        logger.warning("Handover note refinement fell back (%s)", type(exc).__name__)
        return current_draft

    if not isinstance(raw, _HandoverSynthesisLLMOutput):
        return current_draft
    extra_targets = [
        (b.target_actor_id, bundle.character_records[b.target_actor_id])
        for b in current_draft.bonds
        if b.target_actor_id in bundle.character_records
        and all(tid != b.target_actor_id for tid, _ in bond_targets)
    ]
    return _merge_llm_handover_output(
        raw, fallback=current_draft, bond_targets=[*bond_targets, *extra_targets]
    )
