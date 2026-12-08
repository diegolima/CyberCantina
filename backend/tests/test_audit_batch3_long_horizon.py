"""Batch 3 Audit Regression Tests — CC-09 and CC-12 through CC-18."""

from __future__ import annotations

import sqlite3
from typing import Any

import numpy as np
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.affective.dynamics import project_care_to_minute
from app.engine.affective.models import MechanicalTurnSignals
from app.engine.affective.post_turn import (
    _apply_worldview_memory_shifts,
    resolve_post_turn_care_state,
)
from app.engine.affective_engine import seed_initial_care_state
from app.engine.clerk.memories import CompactedMemorySpec
from app.engine.clerk.pipeline import (
    resolve_post_turn_arc_objective,
    run_phase5_post_turn_clerk,
)
from app.engine.context.lore_scope import estimate_messages_tokens
from app.engine.context.zone2_episodic import (
    merge_zone4_recalled_items,
    render_zone2_lod_episodic_summary,
)
from app.engine.llm_client import llm_client
from app.schemas.affective import (
    RelationalEventSpec,
    WorldviewProfile,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterObjective,
    CharacterWizardDraft,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    EpisodicChunkLLMOutput,
    EpisodicChunkRecord,
    ExtractedCharacterMemory,
    MajorEventSpec,
    PreTurnAnalysis,
    RecalledMemoryItem,
    WorldPostTurnDelta,
)
from tests.factories import seed_character, seed_minimal_scenario


def _make_psyche(archetype: str = "balanced") -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Steady",
        valence=0.0,
        arousal=0.4,
        core_drive="Protect the safe house",
        core_fear="Betrayal under fire",
        default_want="Hold the perimeter",
        default_plan="Observe before speaking",
        temperament=temperament_config_for_archetype(archetype),  # type: ignore[arg-type]
        initial_worldview=default_worldview_for_archetype(archetype),  # type: ignore[arg-type]
    )


def test_cc09_zone2_pass2_evicts_low_salience_before_high_salience_keeping_order() -> None:
    """CC-09: Tight Zone 2 budget drops low-salience old chunks before salience >= 8 & newest 2."""
    chunks: list[EpisodicChunkRecord] = []
    for idx in range(7):
        salience = 9 if idx == 1 else 4
        chunks.append(
            EpisodicChunkRecord(
                id=f"c_{idx}",
                campaign_id="camp_cc09",
                start_turn_depth=idx * 4,
                end_turn_depth=idx * 4 + 3,
                leaf_turn_id=f"t_{idx}",
                title=f"Ep {idx}",
                synopsis_text=f"Synopsis line for chapter {idx} with enough detail to consume tokens.",
                summary_text=f"Detailed summary paragraph for chapter {idx}. " * 8,
                salience_score=salience,
                created_at="2026-01-01T00:00:00Z",
            )
        )

    full_rendered, _ = render_zone2_lod_episodic_summary(chunks, lod_summary_chunks=1)
    assert full_rendered is not None
    # Pick a budget that fits [c_1, c_5, c_6] synopses cleanly, forcing 4 chunks to drop
    sample_three, _ = render_zone2_lod_episodic_summary(
        [chunks[1], chunks[5], chunks[6]], lod_summary_chunks=0
    )
    assert sample_three is not None
    three_budget = estimate_messages_tokens([{"role": "system", "content": sample_three}])

    tight_rendered, tiers = render_zone2_lod_episodic_summary(
        chunks,
        budget_tokens=three_budget,
        lod_summary_chunks=0,
    )
    assert tight_rendered is not None
    assert tiers["c_1"] != "dropped"
    assert tiers["c_5"] != "dropped"
    assert tiers["c_6"] != "dropped"
    # Routine low-salience c_0 and c_2 should be dropped before salient c_1 or newest two
    assert tiers["c_0"] == "dropped"
    assert tiers["c_2"] == "dropped"
    # Chronological order preserved in rendered output
    assert tight_rendered.index("Turns 4–7") < tight_rendered.index("Turns 20–23") < tight_rendered.index("Turns 24–27")


def test_cc12_zone4_recall_merge_orders_by_score_with_shard_protection() -> None:
    """CC-12: merge_zone4_recalled_items lets high-scoring personal shard hold Rank 0 and guards shard quota."""
    shared = [
        RecalledMemoryItem(
            id=f"lore_{i}",
            source_type="lore",
            title=f"Shared Lore {i}",
            content=f"Shared lore text {i}",
            short_content=f"Shared {i}",
            score=0.70 - i * 0.05,
        )
        for i in range(4)
    ]
    personal = [
        RecalledMemoryItem(
            id="shard_top",
            source_type="character_shard",
            title="Blood Oath",
            content="Swore never to surrender the relay.",
            short_content="Swore relay oath",
            score=0.92,
        ),
        RecalledMemoryItem(
            id="shard_low",
            source_type="character_shard",
            title="Old Scar",
            content="Minor dockyard scrap.",
            short_content="Old scar",
            score=0.40,
        ),
        RecalledMemoryItem(
            id="lore_0",
            source_type="lore",
            title="Shared Lore 0",
            content="Duplicate with higher score",
            short_content="Shared 0",
            score=0.81,
        ),
    ]

    merged = merge_zone4_recalled_items(shared, personal, personal_shard_quota=2)
    merged_ids = [m.id for m in merged]
    # Rank 0 is the 0.92 personal shard (no longer buried behind 0.70 shared lore)
    assert merged_ids[0] == "shard_top"
    # Highest remaining score lore_0 (0.81 deduplicated) comes next, while shard_low is quota-protected
    assert merged_ids[1] == "lore_0"
    assert "shard_low" in merged_ids[:3]
    assert len(merged_ids) == len(set(merged_ids))


@pytest.mark.asyncio
async def test_cc13_episodic_chunk_includes_turn_zero(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-13: max_summarized_depth defaults to -1 so depth_index=0 enters the first episodic chunk."""
    scenario = seed_minimal_scenario(empty_repo, character_name="Kira")
    camp = scenario.campaign
    char = scenario.character
    bundle0 = empty_repo.get_campaign_state_bundle(camp.id)
    prev_turn = bundle0.active_branch_turns[-1]

    captured_prompts: list[str] = []

    async def fake_llm(
        messages: list[dict[str, str]],
        response_model: type[Any],
        profile: Any = None,
        temperature: float | None = None,
        **kwargs: Any,
    ) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, transition_type="stay")
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Alert")
        if response_model is EpisodicChunkLLMOutput:
            captured_prompts.append("\n".join(m.get("content", "") for m in messages))
            return EpisodicChunkLLMOutput(
                title="Opening Exchange",
                synopsis_text="They met at the cantina bar.",
                summary_text="Turn 0 through 1 established their tense first meeting.",
                keywords=["cantina", "meeting"],
            )
        raise AssertionError(f"Unexpected model {response_model}")

    monkeypatch.setattr(llm_client, "complete_structured", fake_llm)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    # Add Turn 1 and Turn 2 so working_memory_turns=2 triggers first chunk of size 2 covering [0, 1]
    t1 = empty_repo.save_turn_node(
        turn_id="turn_cc13_1",
        campaign_id=camp.id,
        parent_turn_id=prev_turn.id,
        depth_index=1,
        user_message="How are the docks?",
        actor_id=char.id,
        raw_prose="Quiet tonight.",
        cognition=CognitionBlock(feeling="Alert"),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id, speaker_order=[char.id]),
        world_snapshot=prev_turn.world_snapshot.model_copy(update={"turn_id": "turn_cc13_1"}),
        character_state=bundle0.character_states[char.id].model_copy(update={"turn_id": "turn_cc13_1"}),
        recalled_items=[],
    )
    t2 = empty_repo.save_turn_node(
        turn_id="turn_cc13_2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Check the ledger.",
        actor_id=char.id,
        raw_prose="Nothing missing.",
        cognition=CognitionBlock(feeling="Focused"),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id, speaker_order=[char.id]),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "turn_cc13_2"}),
        character_state=t1.character_state.model_copy(update={"turn_id": "turn_cc13_2"}),
        recalled_items=[],
    )
    monkeypatch.setattr(settings.memory_config, "episodic_chunk_size", 2)
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=scenario.world.id,
        character=char,
        completed_turn=t2,
        active_location=scenario.world.locations[0],
        neighbors=[],
        present_characters=[char],
        working_memory_turns=2,
    )
    bundle_after = empty_repo.get_campaign_state_bundle(camp.id)
    assert len(bundle_after.episodic_chunks) == 1
    assert bundle_after.episodic_chunks[0].start_turn_depth == 0
    assert bundle_after.episodic_chunks[0].end_turn_depth == 1
    assert captured_prompts and prev_turn.raw_prose in captured_prompts[0]


def test_cc14_semigroup_bond_relaxation_target_scoping_and_gradual_consolidation() -> None:
    """CC-14: Continuous bond relaxation has no 24h cliff, scopes anchors per target, and cements gradual bonds."""
    psyche = _make_psyche("balanced")
    start = seed_initial_care_state(psyche, initial_elapsed_minutes=0)
    high_bond = start.relations["user"].model_copy(
        update={"warmth": 0.75, "trust": 0.70, "consolidated_warmth": 0.0, "consolidated_trust": 0.0}
    )
    care_in = start.model_copy(update={"relations": {"user": high_bond}})

    # Two 1000m steps must match one 2000m step identically (no 1440m step-cliff)
    one_shot = project_care_to_minute(care_in, target_elapsed_minutes=2000, psyche=psyche)
    mid = project_care_to_minute(care_in, target_elapsed_minutes=1000, psyche=psyche)
    two_step = project_care_to_minute(mid, target_elapsed_minutes=2000, psyche=psyche)
    assert one_shot.relations["user"].warmth == pytest.approx(two_step.relations["user"].warmth, abs=1e-3)
    assert one_shot.relations["user"].trust == pytest.approx(two_step.relations["user"].trust, abs=1e-3)

    # Target-scoped anchor consolidation: bonding memory mentioning 'Kaelen' must NOT consolidate NPC 'c2'
    c2_edge = high_bond.model_copy(
        update={"target_id": "c2", "warmth": 0.30, "trust": 0.25, "consolidated_warmth": 0.0, "consolidated_trust": 0.0}
    )
    multi_care = start.model_copy(update={"relations": {"user": high_bond, "c2": c2_edge}})
    post_multi, _ = resolve_post_turn_care_state(
        multi_care,
        psyche=psyche,
        delta=CharacterAgentDelta(
            relational_events=[
                RelationalEventSpec(target="user", warmth_shift="strong_pos", trust_shift="strong_pos", note="Saved Kaelen."),
                RelationalEventSpec(target="c2", warmth_shift="mild_pos", note="Nodded across the table."),
            ],
            new_memories=[
                ExtractedCharacterMemory(
                    title="Oath to Kaelen",
                    content="Kaelen risked everything to shield me.",
                    significance="bonding",
                    emotional_weight=0.9,
                )
            ],
        ),
        cognition_impulse=None,
        signals=MechanicalTurnSignals(roll_outcome="Clean Success"),
        turn_elapsed_minutes=2,
        target_elapsed_minutes=2,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user", "c2"},
        character_name_map={"c2": "Doran"},
    )
    assert post_multi.relations["user"].consolidated_warmth > 0.40
    # Unmentioned c2 gets at most gentle ~10% consolidation on mild step, NOT 60% strong anchor jump
    assert post_multi.relations["c2"].consolidated_warmth < 0.08

    # Gradual 25-turn positive arc without bonding memories still cements consolidated anchor
    gradual_care = seed_initial_care_state(psyche, initial_elapsed_minutes=0)
    cur_t = 0
    for _step in range(25):
        cur_t += 5
        gradual_care, _ = resolve_post_turn_care_state(
            gradual_care,
            psyche=psyche,
            delta=CharacterAgentDelta(
                relational_events=[
                    RelationalEventSpec(target="user", warmth_shift="mild_pos", trust_shift="mild_pos", note="Reliable teamwork.")
                ]
            ),
            cognition_impulse=None,
            signals=MechanicalTurnSignals(),
            turn_elapsed_minutes=5,
            target_elapsed_minutes=cur_t,
            self_id="c1",
            self_name="Vesper",
            persona_name="Kaelen",
            allowed_target_ids={"user"},
        )
    assert gradual_care.relations["user"].consolidated_warmth > 0.25
    after_14d = project_care_to_minute(
        gradual_care, target_elapsed_minutes=cur_t + 20160, psyche=psyche
    )
    assert after_14d.relations["user"].warmth > 0.35


def test_cc15_worldview_inertia_tether_and_bonding_corroboration() -> None:
    """CC-15: Worldview shifts scale by (1 - inertia), clamp to initial ±0.65, and gate uncorroborated bonding."""
    confidant = _make_psyche("confidant")
    paranoiac = _make_psyche("paranoiac")
    base_wv = WorldviewProfile(benevolence=0.0, belonging=0.0, agency=0.0)
    trauma = [
        ExtractedCharacterMemory(
            title="Ambush at Dawn",
            content="Pinned down under fire.",
            significance="trauma",
            emotional_weight=1.0,
        )
    ]

    wv_conf, _, _ = _apply_worldview_memory_shifts(
        base_wv, trauma, temperament=confidant.temperament, initial_worldview=base_wv
    )
    wv_para, _, _ = _apply_worldview_memory_shifts(
        base_wv, trauma, temperament=paranoiac.temperament, initial_worldview=base_wv
    )
    assert abs(wv_para.benevolence) < abs(wv_conf.benevolence)

    # Repeated extreme trauma cannot exceed initial_worldview ± 0.65 excursion tether
    cur_wv = base_wv
    for _ in range(80):
        cur_wv, _, _ = _apply_worldview_memory_shifts(
            cur_wv, trauma, temperament=confidant.temperament, initial_worldview=base_wv
        )
    assert cur_wv.benevolence >= -0.65
    assert cur_wv.agency >= -0.65

    # Uncorroborated mundane bonding memory does NOT shift worldview; corroborated one does
    mundane_bond = [
        ExtractedCharacterMemory(
            title="Shared Drink",
            content="Passed a flask at the bar.",
            significance="bonding",
            emotional_weight=0.8,
        )
    ]
    unchanged_wv, _, _ = _apply_worldview_memory_shifts(
        base_wv,
        mundane_bond,
        temperament=confidant.temperament,
        initial_worldview=base_wv,
        bonding_corroborated=False,
    )
    assert unchanged_wv == base_wv

    corroborated_wv, _, _ = _apply_worldview_memory_shifts(
        base_wv,
        mundane_bond,
        temperament=confidant.temperament,
        initial_worldview=base_wv,
        bonding_corroborated=True,
    )
    assert corroborated_wv.benevolence > base_wv.benevolence


@pytest.mark.asyncio
async def test_cc16_objective_stability_and_parallel_major_event_wake(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-16: Unrelated refine & premature abandon coerce to keep; parallel Major Event wakes active objective NPCs."""
    prev_obj = CharacterObjective(
        summary="Escort Kira through the Sluice",
        deadline_cue="before dawn",
        set_at_turn_depth=4,
    )

    # Unrelated refine without disruption coerces to keep
    bad_refine_obj, bad_ref_rec, bad_ref_delta = resolve_post_turn_arc_objective(
        prev_obj,
        CharacterAgentDelta(
            objective_action="refine",
            objective_summary="Buy rare vintage wine at the Spire market",
        ),
        turn_depth=5,
        disruption_triggered=False,
    )
    assert bad_refine_obj == prev_obj
    assert bad_ref_rec is None
    assert bad_ref_delta.objective_action == "keep"

    # Premature abandon (age=1 < 3, no disruption, no failure) coerces to keep
    premature_obj, prem_rec, prem_delta = resolve_post_turn_arc_objective(
        prev_obj,
        CharacterAgentDelta(objective_action="abandon"),
        turn_depth=5,
        disruption_triggered=False,
        roll_outcome="Clean Success",
    )
    assert premature_obj == prev_obj
    assert prem_rec is None
    assert prem_delta.objective_action == "keep"

    # Aged (>= 3) or failure-triggered abandon succeeds
    valid_abn, abn_rec, _ = resolve_post_turn_arc_objective(
        prev_obj,
        CharacterAgentDelta(objective_action="abandon"),
        turn_depth=7,
        disruption_triggered=False,
    )
    assert valid_abn is None
    assert abn_rec is not None and abn_rec.action == "abandon"

    # Parallel mode: Major Event wakes non-fast-pathed scene NPC carrying an active arc_objective
    scenario = seed_minimal_scenario(empty_repo, character_name="Kira")
    companion = seed_character(
        empty_repo, owner_id=scenario.user.id, world_id=scenario.world.id, name="Doran"
    )
    loc = scenario.world.locations[0]
    camp = empty_repo.create_campaign(
        name="Parallel Major Event",
        world_id=scenario.world.id,
        character_id=scenario.character.id,
        character_ids=[scenario.character.id, companion.id],
        character_locations={scenario.character.id: loc.id, companion.id: loc.id},
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle.active_branch_turns[-1]
    doran_obj = CharacterObjective(summary="Guard the outer bulkhead", set_at_turn_depth=0)
    turn1 = empty_repo.save_turn_node(
        turn_id="turn_cc16_p1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Open the floodgates!",
        actor_id=scenario.character.id,
        raw_prose="Both Kira and Doran brace as alarms roar across the flooded bay.",
        cognition=CognitionBlock(feeling="Shocked"),
        pre_turn=PreTurnAnalysis(
            active_speaker_id=scenario.character.id,
            speaker_order=[scenario.character.id, companion.id],
        ),
        world_snapshot=root.world_snapshot.model_copy(update={"turn_id": "turn_cc16_p1"}),
        character_state=bundle.character_states[scenario.character.id].model_copy(
            update={"turn_id": "turn_cc16_p1"}
        ),
        extra_character_states=[
            bundle.character_states[companion.id].model_copy(
                update={"turn_id": "turn_cc16_p1", "arc_objective": doran_obj}
            )
        ],
        recalled_items=[],
    )

    doran_calls: list[bool] = []

    async def fake_parallel_llm(
        messages: list[dict[str, str]],
        response_model: type[Any],
        profile: Any = None,
        temperature: float | None = None,
        **kwargs: Any,
    ) -> Any:
        prompt = "\n".join(m.get("content", "") for m in messages)
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                transition_type="stay",
                major_event=MajorEventSpec(
                    scope="location",
                    evocative_title="Bulkhead Rupture",
                    summary="The outer bulkhead collapsed under sea pressure.",
                    keywords=["bulkhead"],
                ),
            )
        if response_model is CharacterAgentDelta:
            if "Doran" in prompt:
                has_disruption = "OBJECTIVE DISRUPTION SIGNAL" in prompt
                doran_calls.append(has_disruption)
                if has_disruption:
                    return CharacterAgentDelta(
                        mood_label="Urgent",
                        objective_action="set",
                        objective_summary="Seal the inner hatch before the bay floods",
                    )
            return CharacterAgentDelta(mood_label="Alert")
        raise AssertionError(f"Unexpected schema {response_model}")

    monkeypatch.setattr(llm_client, "complete_structured", fake_parallel_llm)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=scenario.world.id,
        character=scenario.character,
        completed_turn=turn1,
        active_location=loc,
        neighbors=[],
        present_characters=[scenario.character, companion],
        all_participants=[scenario.character, companion],
        dispatch_mode="parallel",
    )
    # Doran ran once in initial gather (without disruption) AND once woken with disruption_note
    assert True in doran_calls
    doran_state = (updated.character_states or {}).get(companion.id)
    assert doran_state is not None and doran_state.arc_objective is not None
    assert "Seal the inner hatch" in doran_state.arc_objective.summary


@pytest.mark.asyncio
async def test_cc17_offscreen_npc_physical_stance_uses_idle_elapsed(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-17: Returning off-screen NPC clears stale prone stance using accumulated idle minutes."""
    scenario = seed_minimal_scenario(empty_repo, character_name="Kira")
    npc = seed_character(
        empty_repo, owner_id=scenario.user.id, world_id=scenario.world.id, name="Doran"
    )
    loc0 = scenario.world.locations[0]
    camp = empty_repo.create_campaign(
        name="Offscreen Stance",
        world_id=scenario.world.id,
        character_id=scenario.character.id,
        character_ids=[scenario.character.id, npc.id],
        character_locations={scenario.character.id: loc0.id, npc.id: loc0.id},
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id)
    root = b0.active_branch_turns[-1]

    # At t=0 (root), Doran was lying_down; at t=120 Kira spent 2h elsewhere without Doran;
    # at t=122 Doran rejoins on a 2m turn and should reset using full char_idle_elapsed=122 (>= 30m).
    doran_prone_care = seed_initial_care_state(npc.baseline_psyche, initial_elapsed_minutes=0)
    doran_prone_snap = b0.character_states[npc.id].model_copy(
        update={
            "turn_id": root.id,
            "physical_stance": "lying_down",
            "physical_context": "pinned on the floor",
            "care_state": doran_prone_care,
        }
    )
    t1_away = empty_repo.save_turn_node(
        turn_id="turn_cc17_1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Kira checks the corridor alone.",
        actor_id=scenario.character.id,
        raw_prose="Two quiet hours pass along the outer walkway.",
        cognition=CognitionBlock(feeling="Calm"),
        pre_turn=PreTurnAnalysis(active_speaker_id=scenario.character.id, speaker_order=[scenario.character.id]),
        world_snapshot=root.world_snapshot.model_copy(
            update={"turn_id": "turn_cc17_1", "campaign_elapsed_minutes": 120}
        ),
        character_state=b0.character_states[scenario.character.id].model_copy(update={"turn_id": "turn_cc17_1"}),
        extra_character_states=[doran_prone_snap.model_copy(update={"turn_id": "turn_cc17_1"})],
        recalled_items=[],
    )
    t2_rejoin = empty_repo.save_turn_node(
        turn_id="turn_cc17_2",
        campaign_id=camp.id,
        parent_turn_id=t1_away.id,
        depth_index=2,
        user_message="Doran walks over calmly.",
        actor_id=scenario.character.id,
        raw_prose="Doran nods near the doorway.",
        cognition=CognitionBlock(feeling="Calm"),
        pre_turn=PreTurnAnalysis(active_speaker_id=scenario.character.id, speaker_order=[scenario.character.id, npc.id]),
        world_snapshot=t1_away.world_snapshot.model_copy(update={"turn_id": "turn_cc17_2"}),
        character_state=t1_away.character_state.model_copy(update={"turn_id": "turn_cc17_2"}),
        extra_character_states=[doran_prone_snap.model_copy(update={"turn_id": "turn_cc17_2"})],
        recalled_items=[],
    )

    async def fake_llm(
        messages: list[dict[str, str]],
        response_model: type[Any],
        profile: Any = None,
        temperature: float | None = None,
        **kwargs: Any,
    ) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, transition_type="stay")
        if response_model is CharacterAgentDelta:
            # Unmodified echo back — without char_idle_elapsed=122, lying_down would stick
            return CharacterAgentDelta(
                mood_label="Calm",
                physical_stance="lying_down",
                physical_context="pinned on the floor",
            )
        raise AssertionError(f"Unexpected schema {response_model}")

    monkeypatch.setattr(llm_client, "complete_structured", fake_llm)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=scenario.world.id,
        character=scenario.character,
        completed_turn=t2_rejoin,
        active_location=loc0,
        neighbors=[],
        present_characters=[scenario.character, npc],
        all_participants=[scenario.character, npc],
    )
    doran_after = (updated.character_states or {})[npc.id]
    assert doran_after.physical_stance != "lying_down"
    assert doran_after.physical_context == ""


@pytest.mark.asyncio
async def test_cc18_batched_compaction_permanent_cap_and_emotional_weight_rag(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-18: Batches aged ephemeral shards >= 3, caps compacted shards at 20, and weights high-emotion shards."""
    scenario = seed_minimal_scenario(empty_repo, character_name="Kira")
    camp = scenario.campaign
    char = scenario.character
    bundle0 = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle0.active_branch_turns[-1]

    compaction_calls = 0

    async def fake_llm(
        messages: list[dict[str, str]],
        response_model: type[Any],
        profile: Any = None,
        temperature: float | None = None,
        **kwargs: Any,
    ) -> Any:
        nonlocal compaction_calls
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, transition_type="stay")
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Reflective")
        if response_model is CompactedMemorySpec:
            compaction_calls += 1
            return CompactedMemorySpec(
                title="Consolidated Arc Memory",
                content="Merged durable personal memories.",
                keywords=["arc", "merged"],
                emotional_weight=0.75,
            )
        raise AssertionError(f"Unexpected schema {response_model}")

    monkeypatch.setattr(llm_client, "complete_structured", fake_llm)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    # Seed 2 aged ephemeral shards (age=10 >= lifespan=5, below batch=3 and below +20 buffer)
    two_ephemeral = [
        MemoryShard(
            id=f"eph_{i}",
            title=f"Old Ephemeral {i}",
            content=f"Detail {i}",
            origin="clerk_ephemeral",
            created_at_depth=0,
        )
        for i in range(2)
    ]
    await empty_repo.aupdate_campaign_character_memories(camp.id, char.id, two_ephemeral)

    t10 = empty_repo.save_turn_node(
        turn_id="turn_cc18_10",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=10,
        user_message="Check inventory.",
        actor_id=char.id,
        raw_prose="Kira nods quietly.",
        cognition=CognitionBlock(feeling="Steady"),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id, speaker_order=[char.id]),
        world_snapshot=root.world_snapshot.model_copy(update={"turn_id": "turn_cc18_10"}),
        character_state=bundle0.character_states[char.id].model_copy(update={"turn_id": "turn_cc18_10"}),
        recalled_items=[],
    )
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=scenario.world.id,
        character=char,
        completed_turn=t10,
        active_location=scenario.world.locations[0],
        neighbors=[],
        present_characters=[char],
        ephemeral_lifespan_turns=5,
        working_memory_turns=50,
    )
    assert compaction_calls == 0

    # Add 1 more aged ephemeral (total 3) + 21 active compacted shards -> both ephemeral batch & permanent cap run
    many_compacted = [
        MemoryShard(
            id=f"comp_{i}",
            title=f"Compacted {i}",
            content=f"Compacted event {i}",
            origin="compacted",
            significance="consolidated",
            created_at_depth=i,
        )
        for i in range(21)
    ]
    await empty_repo.aupdate_campaign_character_memories(
        camp.id,
        char.id,
        [
            *two_ephemeral,
            MemoryShard(
                id="eph_2",
                title="Old Ephemeral 2",
                content="Detail 2",
                origin="clerk_ephemeral",
                created_at_depth=1,
            ),
            *many_compacted,
        ],
    )
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=scenario.world.id,
        character=char,
        completed_turn=t10,
        active_location=scenario.world.locations[0],
        neighbors=[],
        present_characters=[char],
        ephemeral_lifespan_turns=5,
        working_memory_turns=50,
    )
    assert compaction_calls == 2
    saved_shards = empty_repo.get_raw_campaign_character_memories(camp.id, char.id)
    active_compacted = [
        s
        for s in saved_shards
        if s.origin == "compacted" and empty_repo._is_shard_active_on_branch(s, {root.id, t10.id})
    ]
    assert len(active_compacted) <= 20

    # Hybrid RAG emotional_weight persistence & tie-break preference on equal cosine+lexical relevance
    char2 = empty_repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Lyra Shard",
            tagline="Memory keeper",
            core_persona="Remembers emotional weight.",
            initial_message="Look closely.",
            baseline_psyche=_make_psyche("balanced"),
            memory_shards=[
                MemoryShard(
                    id="s_low",
                    title="Dockside Ration Note",
                    content="Ration crate inventory checked near harbor gate.",
                    keywords=["harbor", "gate"],
                    emotional_weight=0.20,
                ),
                MemoryShard(
                    id="s_high",
                    title="Harbor Gate Betrayal",
                    content="Ration crate inventory checked near harbor gate.",
                    keywords=["harbor", "gate"],
                    emotional_weight=0.98,
                ),
            ],
        ),
        world_id=scenario.world.id,
        owner_id=scenario.user.id,
    )
    with sqlite3.connect(empty_repo.db_path) as conn:
        rows = conn.execute(
            "SELECT id, emotional_weight FROM vector_entries WHERE character_id = ?",
            (char2.id,),
        ).fetchall()
    ew_by_id = {r[0]: r[1] for r in rows}
    assert ew_by_id[f"shard_{char2.id}_0"] == pytest.approx(0.20, abs=1e-4)
    assert ew_by_id[f"shard_{char2.id}_1"] == pytest.approx(0.98, abs=1e-4)

    # Identical embeddings isolate emotional_weight ranking cleanly
    fixed_vec = np.ones(8, dtype=np.float32) / np.sqrt(8.0)
    monkeypatch.setattr(
        "app.db.vector_store._resolve_batch_embeddings",
        lambda texts, is_query=False: pytest.fail("unexpected") if False else _async_vecs(len(texts), fixed_vec),
    )
    with sqlite3.connect(empty_repo.db_path) as conn:
        conn.execute(
            "UPDATE vector_entries SET embedding_blob = ? WHERE character_id = ?",
            (fixed_vec.astype(np.float32).tobytes(), char2.id),
        )
        conn.commit()
    recalled = await empty_repo.vector_store.search_memories(
        queries=["harbor gate ration crate"],
        mentioned_entities=[],
        world_id=scenario.world.id,
        campaign_id=camp.id,
        character_id=char2.id,
        valid_branch_turn_ids=[root.id],
        top_k=4,
    )
    shard_titles = [m.title for m in recalled if m.source_type == "character_shard"]
    assert shard_titles[0] == "Harbor Gate Betrayal"


async def _async_vecs(n: int, vec: np.ndarray) -> tuple[list[np.ndarray], str]:
    from app.db.vector_store import current_embedding_fingerprint

    return ([vec for _ in range(n)], current_embedding_fingerprint())
