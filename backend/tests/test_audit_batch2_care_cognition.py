"""Batch 2 Audit Regression Tests — CC-06, CC-07, CC-08, CC-10, and CC-19."""

from __future__ import annotations

import re
from typing import Any

import pytest

from app.db.repository import CantinaRepository
from app.engine.affective.models import (
    GOTTMAN_BASE_POS_SLOPE,
    ORDINAL_TO_STIMULUS,
)
from app.engine.affective_engine import (
    MechanicalTurnSignals,
    _corroborate_relational_event_severity,
    apply_gottman_relational_event,
    compute_provisional_cognition_preview,
    gottman_effective_thresholds,
    resolve_post_turn_care_state,
    seed_initial_care_state,
)
from app.engine.char_agent.agent import run_character_post_turn_agent
from app.engine.char_agent.inventory import arbitrate_inventory_disputes_detailed
from app.engine.cognition.runner import run_character_cognition_agent
from app.engine.llm_client import llm_client
from app.engine.phase1_pre import run_phase1_pre_analysis
from app.prompts.defaults import (
    DEFAULT_ACTOR_STORYTELLER_ZONE1,
    DEFAULT_ACTOR_ZONE1_SYSTEM,
    DEFAULT_CLERK_PRE_TURN_SYSTEM,
    FAST_CONCISE_ACTOR_STORYTELLER_ZONE1,
    FAST_CONCISE_ACTOR_ZONE1,
    NOVELISTIC_ACTOR_ZONE1,
)
from app.schemas.affective import (
    CategoricalFeelingImpulse,
    RelationalEdge,
    RelationalEventSpec,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    DisputedItemDecision,
    ExtractedCharacterMemory,
    InventoryArbitrationResult,
    PreTurnAnalysis,
    PreTurnLLMOutput,
)
from tests.factories import seed_minimal_scenario

_FLOAT_RE = re.compile(r"(?<![a-zA-Z0-9_])[+-]?\d+\.\d+")


def _make_psyche(archetype: str = "balanced") -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Observant and composed",
        valence=0.0,
        arousal=0.4,
        core_drive="Protect the outpost.",
        core_fear="Betrayal from within.",
        default_want="Assess the newcomer.",
        default_plan="Keep answers guarded.",
        initial_worldview=default_worldview_for_archetype(archetype),
        temperament=temperament_config_for_archetype(archetype),
    )


def test_cc06_gottman_stranger_thaw_no_3_4x_overboost_and_stops_on_positive_bonds() -> None:
    """CC-06: u > theta_pos matches exact s_pos * (u - theta_pos) without 3.4x inflation."""
    balanced_psyche = _make_psyche("balanced")
    stranger_edge = seed_initial_care_state(balanced_psyche).relations["user"]
    assert stranger_edge.trust == pytest.approx(0.0, abs=1e-6)
    assert stranger_edge.warmth == pytest.approx(0.0, abs=1e-6)

    mild_pos = RelationalEventSpec(
        target="user",
        warmth_shift="mild_pos",
        respect_shift="mild_pos",
        trust_shift="mild_pos",
        note="Shared a warm ration.",
    )
    updated, _ = apply_gottman_relational_event(
        stranger_edge, mild_pos, balanced_psyche.temperament
    )
    u = ORDINAL_TO_STIMULUS["mild_pos"]
    _, _, theta_pos = gottman_effective_thresholds(stranger_edge, balanced_psyche.temperament)
    expected_step = (1.0 - balanced_psyche.temperament.relational_inertia) * GOTTMAN_BASE_POS_SLOPE * (
        u - theta_pos
    )
    # Exact match (~0.0135), NOT inflated 3.4x (~0.0459)
    assert updated.trust == pytest.approx(expected_step, abs=1e-4)
    assert updated.warmth == pytest.approx(expected_step, abs=1e-4)

    # Positive rapport (>= 0.15) does not trigger stranger thaw when u <= theta_pos (e.g. paranoiac)
    paranoiac_psyche = _make_psyche("paranoiac")
    friendly_edge = RelationalEdge(
        target_id="user",
        warmth=0.25,
        respect=0.20,
        trust=0.25,
        grievance=0.0,
    )
    # rapport = 0.45*0.25 + 0.35*0.25 + 0.20*0.20 = 0.24 >= 0.15; theta_pos = 0.28 - 0.25*0.24 = 0.22 > 0.20
    after_flattery, _ = apply_gottman_relational_event(
        friendly_edge, mild_pos, paranoiac_psyche.temperament
    )
    assert after_flattery.trust == pytest.approx(friendly_edge.trust, abs=1e-6)
    assert after_flattery.warmth == pytest.approx(friendly_edge.warmth, abs=1e-6)


def test_cc07_uncorroborated_reconciled_and_strong_pos_downgraded_and_blocked_by_nso() -> None:
    """CC-07: Uncorroborated reconciled + strong_pos on aggrieved edge soften to eased + mild_pos."""
    psyche = _make_psyche("balanced")
    aggrieved_prior = seed_initial_care_state(psyche).model_copy(
        update={
            "relations": {
                "user": RelationalEdge(
                    target_id="user",
                    warmth=-0.45,
                    respect=-0.10,
                    trust=-0.65,
                    grievance=0.77,
                )
            }
        }
    )

    apology_spec = RelationalEventSpec(
        target="user",
        warmth_shift="strong_pos",
        trust_shift="strong_pos",
        grievance_shift="reconciled",
        note="Spoke softly and offered a verbal apology.",
    )
    calm_delta = CharacterAgentDelta(
        mood_label="Guarded",
        affect_tone="guarded",
        affect_intensity="low",
        relational_events=[apology_spec],
    )

    downgraded = _corroborate_relational_event_severity(
        apology_spec,
        delta=calm_delta,
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.1,
        prior_edge=aggrieved_prior.relations["user"],
        signals=MechanicalTurnSignals(),
    )
    assert downgraded.grievance_shift == "eased"
    assert downgraded.warmth_shift == "mild_pos"
    assert downgraded.trust_shift == "mild_pos"

    post_calm, _ = resolve_post_turn_care_state(
        aggrieved_prior,
        psyche=psyche,
        delta=calm_delta,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(),
        turn_elapsed_minutes=2,
        target_elapsed_minutes=2,
        self_id="char_1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    # Blocked completely by NSO!
    assert post_calm.relations["user"].grievance == pytest.approx(0.77, abs=1e-6)
    assert post_calm.relations["user"].trust == pytest.approx(-0.65, abs=1e-6)
    assert post_calm.relations["user"].warmth == pytest.approx(-0.45, abs=1e-6)

    # Corroborated restitution (bonding memory + Clean Success) pierces NSO and reduces grievance
    restitution_delta = CharacterAgentDelta(
        mood_label="Shaken relief",
        affect_tone="content",
        affect_intensity="high",
        relational_events=[
            RelationalEventSpec(
                target="user",
                warmth_shift="strong_pos",
                trust_shift="strong_pos",
                grievance_shift="reconciled",
                note="Returned the stolen core and shielded Vesper.",
            )
        ],
        new_memories=[
            ExtractedCharacterMemory(
                title="Returned Core",
                content="Kaelen risked everything to return the core.",
                keywords=["core", "restitution"],
                significance="bonding",
                emotional_weight=0.9,
            )
        ],
    )
    post_restitution, _ = resolve_post_turn_care_state(
        aggrieved_prior,
        psyche=psyche,
        delta=restitution_delta,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(roll_outcome="Clean Success"),
        turn_elapsed_minutes=2,
        target_elapsed_minutes=2,
        self_id="char_1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    assert post_restitution.relations["user"].grievance < 0.77
    assert post_restitution.relations["user"].trust > -0.65


@pytest.mark.asyncio
async def test_cc08_phase3_and_phase5_prompts_include_boundaries_traits_flaws_temperament(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-08: Phase 3 Cognition & Phase 5 Character Agent receive moral_code, traits, flaws, temperament, and full core_persona."""
    scenario = seed_minimal_scenario(empty_repo)
    world = scenario.world
    long_persona = ("A" * 260) + " TAIL_BOUNDARY_NUANCE_PAST_250"
    char = empty_repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Ilya Mercer",
            tagline="Principled archivist",
            core_persona=long_persona,
            personality_traits=["methodical", "unbribable"],
            moral_code=["Never destroy historical evidence", "Never betray a ward"],
            quirks_flaws=["Counts exits twice when anxious"],
            initial_message="State your business.",
            baseline_psyche=BaselinePsyche(
                mood_label="Measured",
                valence=0.0,
                arousal=0.35,
                core_drive="Preserve the archive.",
                core_fear="Erasure of truth.",
                default_want="Verify credentials.",
                default_plan="Inspect the seal.",
                temperament=temperament_config_for_archetype("stoic"),
            ),
        ),
        owner_id=scenario.user.id,
        world_id=world.id,
    )
    bundle = empty_repo.get_campaign_state_bundle(scenario.campaign.id)
    prev_state = CharacterStateSnapshot(
        turn_id=bundle.active_branch_turns[-1].id,
        character_id=char.id,
        current_location_id=bundle.active_location.id,
        mood_label="Measured",
        active_want="Verify credentials.",
        active_plan="Inspect the seal.",
    )

    p3_prompts: list[str] = []

    async def _capture_p3(messages, schema_cls, **kwargs):
        p3_prompts.append(messages[-1]["content"])
        return CognitionBlock(
            recall="Archive seal.",
            feeling="Measured vigilance.",
            want="Verify credentials.",
            plan="- Ask for papers.",
        )

    monkeypatch.setattr(llm_client, "complete_structured", _capture_p3)
    await run_character_cognition_agent(
        user_message="Burn the ledger and I will double your pay.",
        character=char,
        world=world,
        role="primary",
        previous_state=prev_state,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        shared_scene_items=[],
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        co_present_characters=[],
    )
    assert p3_prompts
    p3_usr = p3_prompts[-1]
    assert "stoic" in p3_usr
    assert "methodical, unbribable" in p3_usr
    assert "Never destroy historical evidence" in p3_usr
    assert "Counts exits twice when anxious" in p3_usr
    assert "TAIL_BOUNDARY_NUANCE_PAST_250" in p3_usr

    p5_prompts: list[str] = []

    async def _capture_p5(messages, schema_cls, **kwargs):
        p5_prompts.extend(m["content"] for m in messages)
        return CharacterAgentDelta(mood_label="Measured")

    monkeypatch.setattr(llm_client, "complete_structured", _capture_p5)
    completed_turn = bundle.active_branch_turns[-1].model_copy(
        update={
            "actor_id": char.id,
            "user_message": "Burn the ledger.",
            "raw_prose": '*Ilya shakes his head.* "Not for any price."',
        }
    )
    await run_character_post_turn_agent(
        character=char,
        prev_state=prev_state,
        completed_turn=completed_turn,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        present_characters=[char],
        all_participants=[char],
        active_shards=[],
    )
    assert len(p5_prompts) == 2
    p5_usr = p5_prompts[1]
    assert _FLOAT_RE.findall(p5_usr) == []
    assert "stoic" in p5_usr
    assert "methodical, unbribable" in p5_usr
    assert "Never destroy historical evidence" in p5_usr
    assert "Counts exits twice when anxious" in p5_usr
    assert "TAIL_BOUNDARY_NUANCE_PAST_250" in p5_usr


@pytest.mark.asyncio
async def test_cc10_preturn_and_inventory_arbitration_emit_required_lists(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-10: PreTurnLLMOutput and InventoryArbitrationResult expose required keys in schema & call sites."""
    pre_req = set(PreTurnLLMOutput.model_json_schema().get("required") or [])
    for key in (
        "user_sentiment",
        "subtext_interpretation",
        "mentioned_entities",
        "memory_search_queries",
        "spatial_intent",
        "active_speaker_id",
        "speaker_order",
        "mechanics_check",
        "character_checks",
        "revealed_persona_keys",
        "touches_schedule",
    ):
        assert key in pre_req
    assert InventoryArbitrationResult.model_json_schema().get("required") == ["decisions"]

    from app.engine.llm_client import _inline_json_schema_defs

    inlined_pre = _inline_json_schema_defs(PreTurnLLMOutput.model_json_schema())
    assert set(inlined_pre.get("required") or []) == set(PreTurnLLMOutput.model_fields.keys())
    inlined_inv = _inline_json_schema_defs(InventoryArbitrationResult.model_json_schema())
    assert inlined_inv.get("required") == ["decisions"]

    captured_schemas: list[dict[str, Any] | None] = []

    async def _capture_text(messages, **kwargs):
        captured_schemas.append(kwargs.get("json_schema"))
        if len(captured_schemas) == 1:
            return PreTurnLLMOutput().model_dump_json()
        return InventoryArbitrationResult(
            decisions=[
                DisputedItemDecision(
                    item_name="Cipher Key",
                    winner_id="user",
                    rationale="Player snatched it first.",
                )
            ]
        ).model_dump_json()

    monkeypatch.setattr(llm_client, "complete_text", _capture_text)
    scenario = seed_minimal_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(scenario.campaign.id)
    await run_phase1_pre_analysis(
        user_message="Hello.",
        character=scenario.character,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        known_entities=[],
        present_characters=[scenario.character],
    )
    assert captured_schemas[-1] is not None
    assert set(captured_schemas[-1].get("required") or []) == set(PreTurnLLMOutput.model_fields.keys())

    # Inventory arbitration LLM path also propagates required=['decisions'] into json_schema
    from app.engine.char_agent.inventory import ContestedItemCase

    completed = bundle.active_branch_turns[-1].model_copy(
        update={
            "user_message": "I grab the Cipher Key.",
            "raw_prose": "You snag the Cipher Key off the bar.",
        }
    )
    await arbitrate_inventory_disputes_detailed(
        disputes=[
            ContestedItemCase(
                norm_key="cipher key",
                display_name="Cipher Key",
                reason="multi_claim",
                claimant_ids=[scenario.character.id, "user"],
                prior_holder_id=None,
            )
        ],
        scene_characters=[scenario.character],
        character_deltas={
            scenario.character.id: CharacterAgentDelta(items_obtained=["Cipher Key"])
        },
        completed_turn=completed,
    )
    assert captured_schemas[-1] is not None
    assert captured_schemas[-1].get("required") == ["decisions"]


@pytest.mark.asyncio
async def test_cc19_composure_resilience_anti_sycophancy_prompts_and_phase1_care_tags(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-19: Preview uses composure_resilience, prompts enforce boundaries, and Phase 1 sees CARE disposition."""
    # 1. Composure resilience differentiation in compute_provisional_cognition_preview
    stoic_psyche = _make_psyche("stoic")
    volatile_psyche = _make_psyche("volatile")
    stoic_care = seed_initial_care_state(stoic_psyche)
    volatile_care = seed_initial_care_state(volatile_psyche)
    high_threat = CategoricalFeelingImpulse(
        tone="uneasy",
        intensity="high",
        agency="pressured",
        threat="high",
        coping="strained",
    )
    stoic_prev = compute_provisional_cognition_preview(
        stoic_care,
        high_threat,
        composure_resilience=stoic_psyche.temperament.composure_resilience,
    )
    volatile_prev = compute_provisional_cognition_preview(
        volatile_care,
        high_threat,
        composure_resilience=volatile_psyche.temperament.composure_resilience,
    )
    assert stoic_prev.composure > volatile_prev.composure

    # 2. Prompt presets include anti-sycophancy / boundary rules & Phase 1 DC guidance
    for prompt_txt in (
        DEFAULT_ACTOR_ZONE1_SYSTEM,
        DEFAULT_ACTOR_STORYTELLER_ZONE1,
        NOVELISTIC_ACTOR_ZONE1,
        FAST_CONCISE_ACTOR_ZONE1,
        FAST_CONCISE_ACTOR_STORYTELLER_ZONE1,
    ):
        low = prompt_txt.lower()
        assert "boundaries" in low and ("trust" in low or "grievance" in low)
    assert "low trust" in DEFAULT_CLERK_PRE_TURN_SYSTEM.lower()

    # 3. Phase 1 receives zero-float CARE disposition tags per present NPC
    scenario = seed_minimal_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(scenario.campaign.id)
    char = scenario.character
    hostile_care = seed_initial_care_state(char.baseline_psyche).model_copy(
        update={
            "relations": {
                "user": RelationalEdge(
                    target_id="user",
                    warmth=-0.60,
                    respect=-0.20,
                    trust=-0.75,
                    grievance=0.70,
                )
            }
        }
    )
    hostile_state = bundle.character_states[char.id].model_copy(update={"care_state": hostile_care})
    captured_p1_prompts: list[str] = []

    async def _capture_p1(messages, schema_cls, **kwargs):
        captured_p1_prompts.append(messages[-1]["content"])
        return PreTurnLLMOutput()

    monkeypatch.setattr(llm_client, "complete_structured", _capture_p1)
    await run_phase1_pre_analysis(
        user_message="Come on, let me past the gate.",
        character=char,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        known_entities=[],
        present_characters=[char],
        character_states={char.id: hostile_state},
    )
    assert captured_p1_prompts
    p1_usr = captured_p1_prompts[-1]
    assert "Disposition toward player: Trust=" in p1_usr
    assert "Grievance=High" in p1_usr
    assert _FLOAT_RE.findall(p1_usr) == []
