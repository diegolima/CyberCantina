"""Regression tests for Follow-Up Batch A (`CC-F1`, `CC-F2`, `CC-F3` Part 1)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.db.repository import CantinaRepository
from app.engine.affective.dynamics import (
    _gottman_influence,
    apply_gottman_relational_event,
)
from app.engine.affective.hydration import seed_initial_care_state
from app.engine.affective.models import GOTTMAN_BASE_POS_SLOPE, MechanicalTurnSignals
from app.engine.affective.post_turn import (
    _corroborate_relational_event_severity,
    resolve_post_turn_care_state,
)
from app.schemas.affective import (
    AffectiveCareState,
    RelationalEdge,
    RelationalEventSpec,
    TemperamentArchetype,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import BaselinePsyche
from app.schemas.turn import CharacterAgentDelta, ExtractedCharacterMemory


def _make_psyche(archetype: TemperamentArchetype) -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Observant and composed",
        valence=0.0,
        arousal=0.4,
        core_drive="Survive and protect the cantina.",
        core_fear="Betrayal from the inside.",
        default_want="Gauge the newcomer.",
        default_plan="Keep conversation measured.",
        initial_worldview=default_worldview_for_archetype(archetype),
        temperament=temperament_config_for_archetype(archetype),
    )


# ---------------------------------------------------------------------------
# CC-F1: Monotonic Gottman Stranger Thaw & Post-Influence Proud Rival Warmth
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "archetype",
    ["balanced", "stoic", "volatile", "confidant", "paranoiac", "proud_rival"],
)
def test_ccf1_gottman_influence_monotone_for_all_archetypes(
    archetype: TemperamentArchetype,
) -> None:
    """I(0) == 0 and I(u) is monotonically non-decreasing across [0, 1] for every archetype."""
    psyche = _make_psyche(archetype)
    temp = psyche.temperament
    s_pos = GOTTMAN_BASE_POS_SLOPE
    s_neg = GOTTMAN_BASE_POS_SLOPE * temp.negativity_ratio
    for allow_thaw in (False, True):
        assert (
            _gottman_influence(
                0.0,
                theta_neg=temp.theta_neg_base,
                theta_neg_base=temp.theta_neg_base,
                theta_pos=temp.theta_pos_base,
                s_pos=s_pos,
                s_neg=s_neg,
                allow_stranger_thaw=allow_thaw,
            )
            == 0.0
        )
        prev = 0.0
        for step in range(1, 101):
            u = step / 100.0
            val = _gottman_influence(
                u,
                theta_neg=temp.theta_neg_base,
                theta_neg_base=temp.theta_neg_base,
                theta_pos=temp.theta_pos_base,
                s_pos=s_pos,
                s_neg=s_neg,
                allow_stranger_thaw=allow_thaw,
            )
            assert val >= prev - 1e-12, (
                f"{archetype} allow_thaw={allow_thaw} dropped at u={u}: {val} < {prev}"
            )
            prev = val


def test_ccf1_paranoiac_thaws_slower_than_balanced_and_proud_rival_warmth_resists() -> None:
    """Guarded paranoiac thaws slower than balanced; proud_rival resists warmth post-influence."""
    mild_pos = RelationalEventSpec(
        target="user",
        warmth_shift="mild_pos",
        trust_shift="mild_pos",
        note="Shared rations quietly.",
    )
    balanced = _make_psyche("balanced")
    bal_edge = seed_initial_care_state(balanced).relations["user"]
    bal_next, _ = apply_gottman_relational_event(bal_edge, mild_pos, balanced.temperament)

    paranoiac = _make_psyche("paranoiac")
    par_edge = seed_initial_care_state(paranoiac).relations["user"]
    par_next, _ = apply_gottman_relational_event(par_edge, mild_pos, paranoiac.temperament)

    assert 0.0 < (par_next.warmth - par_edge.warmth) < (bal_next.warmth - bal_edge.warmth)
    assert 0.0 < (par_next.trust - par_edge.trust) < (bal_next.trust - bal_edge.trust)

    proud = _make_psyche("proud_rival")
    proud_edge = seed_initial_care_state(proud).relations["user"]
    assert proud_edge.respect < 0.10
    for shift in ("mild_pos", "strong_pos"):
        ev = RelationalEventSpec(
            target="user",
            warmth_shift=shift,
            trust_shift=shift,
            respect_shift="none",
            note="Cooperative exchange.",
        )
        next_edge, _ = apply_gottman_relational_event(proud_edge, ev, proud.temperament)
        dw = next_edge.warmth - proud_edge.warmth
        dt = next_edge.trust - proud_edge.trust
        assert dt > 0.0
        assert dw <= 0.5 * dt + 1e-9


# ---------------------------------------------------------------------------
# CC-F2: Non-Circular Reconciliation Corroboration & Post-Corroboration Order
# ---------------------------------------------------------------------------


def test_ccf2_polite_apology_with_bonding_memory_and_obligation_does_not_bypass() -> None:
    """Circular 'Polite apology' + generic bonding memory + LLM obligation cannot shift grievance or worldview."""
    psyche = _make_psyche("paranoiac")
    base_wv = psyche.initial_worldview
    aggrieved_edge = RelationalEdge(
        target_id="user",
        warmth=-0.35,
        trust=-0.40,
        respect=-0.10,
        grievance=0.45,
    )
    prior_state = seed_initial_care_state(psyche, initial_elapsed_minutes=0).model_copy(
        update={
            "active_worldview": base_wv,
            "relations": {"user": aggrieved_edge},
        }
    )

    delta = CharacterAgentDelta(
        relational_events=[
            RelationalEventSpec(
                target="user",
                warmth_shift="strong_pos",
                trust_shift="strong_pos",
                respect_shift="strong_pos",
                obligation_shift="strong_pos",
                grievance_shift="reconciled",
                note="Polite apology after our argument.",
            )
        ],
        new_memories=[
            ExtractedCharacterMemory(
                title="Polite Apology",
                content="They offered a polite apology.",
                significance="bonding",
                emotional_weight=0.9,
            )
        ],
    )
    post, _ = resolve_post_turn_care_state(
        prior_state,
        psyche=psyche,
        delta=delta,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=5,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    # Grievance remains locked by paranoiac NSO / softened reconciled -> eased (no reconciliation leap)
    assert post.relations["user"].grievance >= aggrieved_edge.grievance - 1e-4
    # Layer 1 worldview must NOT shift upward on uncorroborated bonding memory
    assert post.active_worldview == base_wv


@pytest.mark.parametrize(
    "permissive_note",
    [
        "Watched him return to the dock.",
        "Tried to save time before curfew.",
        "She took a step back from the door.",
        "He proved polite during the briefing.",
        "Quietly forgave the tone of voice.",
        "Talked about life in the lower ward.",
    ],
)
def test_ccf2_permissive_substrings_do_not_corroborate_reconciliation(
    permissive_note: str,
) -> None:
    """Removed permissive substrings cannot validate unearned reconciliation."""
    aggrieved = RelationalEdge(target_id="user", grievance=0.50, trust=-0.35)
    spec = RelationalEventSpec(
        target="user",
        warmth_shift="strong_pos",
        trust_shift="strong_pos",
        respect_shift="strong_pos",
        grievance_shift="reconciled",
        note=permissive_note,
    )
    corroborated = _corroborate_relational_event_severity(
        spec,
        delta=CharacterAgentDelta(),
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(),
    )
    assert corroborated.grievance_shift == "eased"
    assert corroborated.warmth_shift == "mild_pos"
    assert corroborated.trust_shift == "mild_pos"
    assert corroborated.respect_shift == "mild_pos"


def test_ccf2_costly_vow_target_scoping_and_contested_reaction_roll() -> None:
    """Wrong-target/unscoped vows and contested_reaction rolls must not corroborate; valid proof does."""
    aggrieved = RelationalEdge(target_id="user", grievance=0.40, trust=-0.30)
    reconcil_spec = RelationalEventSpec(
        target="user",
        warmth_shift="strong_pos",
        trust_shift="strong_pos",
        grievance_shift="reconciled",
        note="Spoke in quiet tones.",
    )

    # 1. Costly vow naming another NPC ('Doran') must NOT bleed into 'user'
    other_target_vow = CharacterAgentDelta(
        new_memories=[
            ExtractedCharacterMemory(
                title="Oath to Doran",
                content="Doran shielded me when the roof collapsed.",
                significance="vow",
                emotional_weight=0.95,
            )
        ]
    )
    bleed_blocked = _corroborate_relational_event_severity(
        reconcil_spec,
        delta=other_target_vow,
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(),
        persona_name="Kaelen",
        character_name_map={"c2": "Doran"},
        candidate_target_ids=("user",),
        single_target_id="user",
    )
    assert bleed_blocked.grievance_shift == "eased"

    # 2. Unscoped self-referential vow without costly sacrifice/restitution phrasing does NOT corroborate
    empty_vow = CharacterAgentDelta(
        new_memories=[
            ExtractedCharacterMemory(
                title="Personal Vow",
                content="I vowed to survive another winter alone.",
                significance="vow",
                emotional_weight=0.85,
            )
        ]
    )
    vague_blocked = _corroborate_relational_event_severity(
        reconcil_spec,
        delta=empty_vow,
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(),
        persona_name="Kaelen",
    )
    assert vague_blocked.grievance_shift == "eased"

    # 3. Costly target-scoped vow naming Kaelen DOES corroborate
    kaelen_vow = CharacterAgentDelta(
        new_memories=[
            ExtractedCharacterMemory(
                title="Oath to Kaelen",
                content="Kaelen shielded me from the blast and saved my life.",
                significance="vow",
                emotional_weight=0.95,
            )
        ]
    )
    vow_passed = _corroborate_relational_event_severity(
        reconcil_spec,
        delta=kaelen_vow,
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(),
        persona_name="Kaelen",
        candidate_target_ids=("user",),
        single_target_id="user",
    )
    assert vow_passed.grievance_shift == "reconciled"
    assert vow_passed.trust_shift == "strong_pos"

    # 4. Contested reaction roll ('contested_reaction') does NOT corroborate, while 'active_attempt' DOES
    contested_blocked = _corroborate_relational_event_severity(
        reconcil_spec,
        delta=CharacterAgentDelta(),
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(
            roll_outcome="Critical Success", roll_check_role="contested_reaction"
        ),
    )
    assert contested_blocked.grievance_shift == "eased"

    active_passed = _corroborate_relational_event_severity(
        reconcil_spec,
        delta=CharacterAgentDelta(),
        cognition_impulse=None,
        is_shock=False,
        tau_obs=0.0,
        alpha_surp=0.0,
        prior_edge=aggrieved,
        signals=MechanicalTurnSignals(
            roll_outcome="Clean Success", roll_check_role="active_attempt"
        ),
    )
    assert active_passed.grievance_shift == "reconciled"

    # 5. Contested reaction roll also cannot corroborate Layer 1 bonding worldview shift on a mundane memory
    psyche = _make_psyche("confidant")
    base_state: AffectiveCareState = seed_initial_care_state(psyche, initial_elapsed_minutes=0)
    mundane_delta = CharacterAgentDelta(
        relational_events=[
            RelationalEventSpec(target="user", warmth_shift="mild_pos", note="Tense stare.")
        ],
        new_memories=[
            ExtractedCharacterMemory(
                title="Shared Drink",
                content="Passed a flask.",
                significance="bonding",
                emotional_weight=0.8,
            )
        ],
    )
    no_shift, _ = resolve_post_turn_care_state(
        base_state,
        psyche=psyche,
        delta=mundane_delta,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(
            roll_outcome="Clean Success", roll_check_role="contested_reaction"
        ),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=5,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    assert no_shift.active_worldview == base_state.active_worldview

    # Objective restitution item transfer corroborates both reconciliation and worldview
    restitution_delta = CharacterAgentDelta(
        items_obtained=["stolen_medkit"],
        relational_events=[
            RelationalEventSpec(
                target="user",
                warmth_shift="strong_pos",
                trust_shift="strong_pos",
                grievance_shift="reconciled",
                note="Handed over the stolen medkit.",
            )
        ],
        new_memories=[
            ExtractedCharacterMemory(
                title="Medkit Restored",
                content="Returned the needed medkit.",
                significance="bonding",
                emotional_weight=0.85,
            )
        ],
    )
    aggrieved_state = base_state.model_copy(update={"relations": {"user": aggrieved}})
    restored, _ = resolve_post_turn_care_state(
        aggrieved_state,
        psyche=psyche,
        delta=restitution_delta,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=5,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    assert restored.relations["user"].grievance < aggrieved.grievance
    assert restored.active_worldview.benevolence > base_state.active_worldview.benevolence


# ---------------------------------------------------------------------------
# CC-F3 Part 1: idx_vector_entries_source_char Index & MULTI-INDEX OR Query Plan
# ---------------------------------------------------------------------------


def test_ccf3_vector_entries_source_char_index_and_multi_index_or_plan(
    tmp_path: Path,
) -> None:
    """idx_vector_entries_source_char is created on fresh and migrated DBs and eliminates full SCAN."""
    fresh_db = tmp_path / "fresh.sqlite"
    CantinaRepository(db_path=str(fresh_db)).init_db()
    with sqlite3.connect(fresh_db) as conn:
        idx_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_vector_entries_source_char'"
        ).fetchone()
        assert idx_row is not None

        plan_rows = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT id, source_type
            FROM vector_entries
            WHERE (world_id = 'w1' AND source_type = 'lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = 'c1'))
               OR (world_id = 'w1' AND source_type = 'location_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = 'c1'))
               OR (world_id = 'w1' AND source_type = 'container_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = 'c1'))
               OR (source_type = 'character_shard' AND character_id IN ('ch1', 'ch2'))
               OR (campaign_id = 'c1' AND source_type IN ('episodic_chunk', 'turn_verbatim'))
            """
        ).fetchall()
    details = [str(r[3]) for r in plan_rows]
    joined = "\n".join(details)
    assert "MULTI-INDEX OR" in joined
    assert not any("SCAN vector_entries" in line for line in details)

    # Simulate legacy DB missing idx_vector_entries_source_char
    legacy_db = tmp_path / "legacy.sqlite"
    CantinaRepository(db_path=str(legacy_db)).init_db()
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("DROP INDEX IF EXISTS idx_vector_entries_source_char")
        conn.commit()
    CantinaRepository(db_path=str(legacy_db)).init_db()
    with sqlite3.connect(legacy_db) as conn:
        migrated_idx = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_vector_entries_source_char'"
        ).fetchone()
    assert migrated_idx is not None
