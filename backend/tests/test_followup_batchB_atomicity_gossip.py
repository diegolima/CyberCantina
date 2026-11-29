"""Regression tests for Follow-Up Batch B (`CC-F4a`–`CC-F4e`)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.affective.hydration import seed_initial_care_state
from app.engine.affective.models import MechanicalTurnSignals
from app.engine.affective.post_turn import resolve_post_turn_care_state
from app.engine.clerk.gossip import verify_prose_gossip_exchanges
from app.engine.phase1_pre import resolve_character_dice_checks
from app.engine.telemetry import active_turn_telemetry
from app.routers import campaigns as campaigns_facade
from app.schemas.affective import (
    RelationalEdge,
    RelationalEventSpec,
    TemperamentArchetype,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterObjective,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
)
from app.schemas.persona import PersonaCreatePayload, PersonaLoreEntry
from app.schemas.telemetry import LlmCallTelemetry
from app.schemas.turn import (
    CharacterAgentDelta,
    ExtractedCharacterMemory,
    MechanicsTrigger,
    PreTurnAnalysis,
)
from app.services.zcc_campaign_io import (
    extract_campaign_export_bundle,
    ingest_campaigns_atomic,
)
from tests.factories import seed_character, seed_minimal_scenario, seed_user, seed_world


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
# CC-F4a: Post-Gottman Gradual Consolidation Gate & 'you' User Alias
# ---------------------------------------------------------------------------


def test_ccf4a_gottman_blocked_flattery_does_not_consolidate_and_you_alias_credits_user() -> None:
    """Blocked flattery keeps consolidated_warmth/trust unchanged; 'you' memory consolidates 'user'."""
    psyche = _make_psyche("paranoiac")
    aggrieved = RelationalEdge(
        target_id="user",
        warmth=-0.35,
        trust=-0.40,
        respect=-0.10,
        grievance=0.45,
        consolidated_warmth=0.12,
        consolidated_trust=0.08,
    )
    prior_care = seed_initial_care_state(psyche, initial_elapsed_minutes=0).model_copy(
        update={"relations": {"user": aggrieved}}
    )
    flattery = CharacterAgentDelta(
        relational_events=[
            RelationalEventSpec(
                target="user",
                warmth_shift="mild_pos",
                trust_shift="mild_pos",
                grievance_shift="eased",
                note="Offered a compliment.",
            )
        ]
    )
    post_blocked, _ = resolve_post_turn_care_state(
        prior_care,
        psyche=psyche,
        delta=flattery,
        cognition_impulse=None,
        signals=MechanicalTurnSignals(),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=5,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user"},
    )
    assert post_blocked.relations["user"].warmth == pytest.approx(aggrieved.warmth, abs=1e-6)
    assert post_blocked.relations["user"].trust == pytest.approx(aggrieved.trust, abs=1e-6)
    assert post_blocked.relations["user"].consolidated_warmth == pytest.approx(0.12, abs=1e-6)
    assert post_blocked.relations["user"].consolidated_trust == pytest.approx(0.08, abs=1e-6)

    # First-person 'You shielded me' on a multi-target turn consolidates 'user' (60%) without bleeding to c2
    bal_psyche = _make_psyche("balanced")
    user_bond = RelationalEdge(
        target_id="user",
        warmth=0.60,
        trust=0.55,
        consolidated_warmth=0.0,
        consolidated_trust=0.0,
    )
    c2_bond = RelationalEdge(
        target_id="c2",
        warmth=0.30,
        trust=0.25,
        consolidated_warmth=0.0,
        consolidated_trust=0.0,
    )
    multi_care = seed_initial_care_state(bal_psyche, initial_elapsed_minutes=0).model_copy(
        update={"relations": {"user": user_bond, "c2": c2_bond}}
    )
    post_multi, _ = resolve_post_turn_care_state(
        multi_care,
        psyche=bal_psyche,
        delta=CharacterAgentDelta(
            relational_events=[
                RelationalEventSpec(
                    target="user",
                    warmth_shift="strong_pos",
                    trust_shift="strong_pos",
                    note="You shielded me in the firefight.",
                ),
                RelationalEventSpec(
                    target="c2",
                    warmth_shift="mild_pos",
                    note="Doran watched from the booth.",
                ),
            ],
            new_memories=[
                ExtractedCharacterMemory(
                    title="Oath Under Fire",
                    content="You shielded me when the blaster bolts hit.",
                    significance="bonding",
                    emotional_weight=0.9,
                )
            ],
        ),
        cognition_impulse=None,
        signals=MechanicalTurnSignals(roll_outcome="Clean Success"),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=5,
        self_id="c1",
        self_name="Vesper",
        persona_name="Kaelen",
        allowed_target_ids={"user", "c2"},
        character_name_map={"c2": "Doran"},
    )
    assert post_multi.relations["user"].consolidated_warmth > 0.35
    assert post_multi.relations["c2"].consolidated_warmth < 0.08


# ---------------------------------------------------------------------------
# CC-F4b: .zcc Campaign Export Preserves emotional_weight
# ---------------------------------------------------------------------------


def test_ccf4b_zcc_export_import_preserves_vector_emotional_weight(
    empty_repo: CantinaRepository,
) -> None:
    """Exporting and re-importing a campaign preserves character_shard emotional_weight."""
    user = seed_user(empty_repo, username="ccf4b_user", role="admin")
    scenario = seed_minimal_scenario(empty_repo, owner_id=user.id, character_name="Sera")
    camp_id = scenario.campaign.id
    char_id = scenario.character.id

    # Seed a character_shard vector entry with explicit emotional_weight=0.9
    shard_id = "shard_weighted_1"
    conn = empty_repo.vector_store._connect()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO vector_entries (
                id, source_type, world_id, character_id, campaign_id,
                title, content, keywords_json, embedding_blob,
                embedding_fingerprint, emotional_weight
            ) VALUES (?, 'character_shard', ?, ?, ?, ?, ?, '["core"]', ?, ?, ?)
            """,
            (
                shard_id,
                scenario.world.id,
                char_id,
                camp_id,
                "Saved at Reactor",
                "Kaelen risked everything at the core.",
                b"\x00\x00\x80\x3f",
                "local_hash|1",
                0.9,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    extracted = extract_campaign_export_bundle(empty_repo, camp_id, owner_id=user.id)
    exported_vectors = extracted.campaign_payload.get("vector_entries", [])
    matching = [v for v in exported_vectors if v.get("id") == shard_id]
    assert len(matching) == 1
    assert matching[0]["emotional_weight"] == pytest.approx(0.9)

    id_remap = {
        scenario.world.id: scenario.world.id,
        char_id: char_id,
        **{loc.id: loc.id for loc in scenario.world.locations},
    }
    imported_names, import_errs = ingest_campaigns_atomic(
        empty_repo,
        campaigns_data=[extracted.campaign_payload],
        user_id=user.id,
        id_remap=id_remap,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert import_errs == []
    assert len(imported_names) == 1
    imported_camp = next(
        c
        for c in empty_repo.list_campaigns(owner_id=user.id)
        if c.id != camp_id and c.name == imported_names[0]
    )

    conn = empty_repo.vector_store._connect()
    try:
        imported_row = conn.execute(
            """
            SELECT emotional_weight
            FROM vector_entries
            WHERE campaign_id = ? AND source_type = 'character_shard'
            """,
            (imported_camp.id,),
        ).fetchone()
    finally:
        conn.close()
    assert imported_row is not None
    assert imported_row["emotional_weight"] == pytest.approx(0.9)


# ---------------------------------------------------------------------------
# CC-F4c: phase5_pending 409 Guards & Retry Telemetry Merge
# ---------------------------------------------------------------------------


def test_ccf4c_phase5_pending_blocks_advance_nonleaf_retry_and_preserves_telemetry(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pending Phase 5 turn blocks Turn 2 (409), blocks non-leaf retry (409), and merges Phase 5 telemetry on leaf retry."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("ccf4c_user", role="admin")
    client.headers.update(headers)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    world = seed_world(repo, owner_id=user_id)
    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Tarek Guard",
            tagline="Deck officer",
            core_persona="Methodical under pressure.",
            initial_message="Systems nominal.",
            baseline_psyche=BaselinePsyche(
                mood_label="Focused",
                valence=0.1,
                arousal=0.4,
                core_drive="Hold the airlock",
                core_fear="Hull breach",
                default_want="Verify pressure seals",
                default_plan="Run diagnostics.",
                default_objective=CharacterObjective(
                    summary="Verify all airlock seals",
                    deadline_cue="before undocking",
                ),
            ),
        ),
        owner_id=user_id,
        world_id=world.id,
    )
    camp_res = client.post(
        "/api/campaigns",
        json={
            "name": "CCF4c Campaign",
            "world_id": world.id,
            "character_id": char.id,
            "character_ids": [char.id],
        },
    )
    assert camp_res.status_code == 200
    camp_bundle = camp_res.json()
    camp_id = camp_bundle["campaign"]["id"]
    root_turn_id = camp_bundle["active_branch_turns"][0]["id"]

    async def _fake_phase1(*args, **kwargs):
        col = active_turn_telemetry.get()
        if col is not None:
            col.record_call(
                LlmCallTelemetry(
                    phase="phase1_pre",
                    label="phase1_router",
                    model="test-model",
                    prompt_tokens=110,
                    completion_tokens=30,
                    usage_source="exact",
                )
            )
        return PreTurnAnalysis(
            user_sentiment="direct",
            subtext_interpretation="checking seals",
            active_speaker_id=char.id,
            speaker_order=[char.id],
        )

    async def _fake_phase3(*args, **kwargs):
        col = active_turn_telemetry.get()
        if col is not None:
            col.record_call(
                LlmCallTelemetry(
                    phase="phase3_cognition",
                    label=f"cognition:{char.name}",
                    model="test-model",
                    prompt_tokens=140,
                    completion_tokens=45,
                    usage_source="exact",
                )
            )
        return {
            char.id: CognitionBlock(
                recall="Airlock seals checked.",
                feeling="Steady.",
                tone="calm",
                intensity="low",
                agency="balanced",
                threat="none",
                coping="adequate",
                want="Finish pressure check.",
                plan="- Seal outer hatch.",
            )
        }

    async def _fake_phase4(*args, **kwargs):
        col = active_turn_telemetry.get()
        if col is not None:
            col.record_call(
                LlmCallTelemetry(
                    phase="phase4_prose",
                    label=f"prose:{char.name}",
                    model="test-model",
                    prompt_tokens=200,
                    completion_tokens=60,
                    usage_source="exact",
                )
            )
        yield {"event": "prose_delta", "data": {"delta": '*Tarek taps the gauge.* "Green across the board."'}}
        yield {
            "event": "actor_finished",
            "data": {
                "cognition": CognitionBlock(
                    recall="Airlock seals checked.",
                    feeling="Steady.",
                    tone="calm",
                    intensity="low",
                    agency="balanced",
                    threat="none",
                    coping="adequate",
                    want="Finish pressure check.",
                    plan="- Seal outer hatch.",
                ).model_dump(),
                "raw_prose": '*Tarek taps the gauge.* "Green across the board."',
            },
        }

    async def _failing_phase5(*args, **kwargs):
        raise RuntimeError("Simulated Clerk outage")

    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", _fake_phase1)
    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", _fake_phase3)
    monkeypatch.setattr(campaigns_facade, "stream_phase4_prose", _fake_phase4)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", _failing_phase5)

    with client.stream(
        "POST",
        f"/api/campaigns/{camp_id}/turns/stream",
        json={"user_message": "Report status."},
    ) as resp:
        assert resp.status_code == 200
        _ = resp.read()

    bundle_failed = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    turn1 = bundle_failed.active_branch_turns[-1]
    assert turn1.telemetry is not None and turn1.telemetry.phase5_pending is True
    assert turn1.telemetry.phases["phase1_pre"].total_prompt_tokens == 110
    assert turn1.telemetry.phases["phase4_prose"].total_prompt_tokens == 200

    # Advancing or streaming Turn 2 while Turn 1 is pending MUST return 409
    stream_block = client.post(
        f"/api/campaigns/{camp_id}/turns/stream",
        json={"user_message": "Open the hatch."},
    )
    assert stream_block.status_code == 409

    sync_block = client.post(
        f"/api/campaigns/{camp_id}/turns",
        json={"user_message": "Open the hatch."},
    )
    assert sync_block.status_code == 409

    # Retrying a non-leaf turn (root_turn_id) MUST return 409
    nonleaf_retry = client.post(
        f"/api/campaigns/{camp_id}/turns/{root_turn_id}/retry-phase5"
    )
    assert nonleaf_retry.status_code == 409

    # Restore Phase 5 Clerk with Phase 5 telemetry recording and retry active leaf turn1
    from app.engine.phase5_clerk import run_phase5_post_turn_clerk as real_phase5

    async def _recording_phase5(*args, **kwargs):
        col = active_turn_telemetry.get()
        if col is not None:
            col.record_call(
                LlmCallTelemetry(
                    phase="phase5_clerk",
                    label="phase5_world",
                    model="test-model",
                    prompt_tokens=95,
                    completion_tokens=25,
                    usage_source="exact",
                )
            )
        return await real_phase5(*args, **kwargs)

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", _recording_phase5)

    retry_ok = client.post(f"/api/campaigns/{camp_id}/turns/{turn1.id}/retry-phase5")
    assert retry_ok.status_code == 200
    retried_turn = retry_ok.json()["active_branch_turns"][-1]
    tel = retried_turn["telemetry"]
    assert tel["phase5_pending"] is False
    # Original Phase 1/3/4 telemetry preserved alongside newly recorded Phase 5 metrics
    assert tel["phases"]["phase1_pre"]["total_prompt_tokens"] == 110
    assert tel["phases"]["phase3_cognition"]["total_prompt_tokens"] == 140
    assert tel["phases"]["phase4_prose"]["total_prompt_tokens"] == 200
    assert tel["phases"]["phase5_clerk"]["total_prompt_tokens"] >= 95
    assert tel["total_prompt_tokens"] >= 110 + 140 + 200 + 95


# ---------------------------------------------------------------------------
# CC-F4d: Fallback mechanics_check Social Roll Polarity Outside /party invite
# ---------------------------------------------------------------------------


def test_ccf4d_fallback_social_check_uses_contested_reaction_outside_party_invite(
    empty_repo: CantinaRepository,
) -> None:
    """Fallback social/persuasion rolls outside /party invite resolve as contested_reaction."""
    user = seed_user(empty_repo, username="ccf4d_user")
    world = seed_world(empty_repo, owner_id=user.id)
    npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Vesper")

    persuasion_rolls = resolve_character_dice_checks(
        [npc],
        character_checks=[],
        fallback_trigger=MechanicsTrigger(
            requires_roll=True,
            action_description="Convince Vesper to share the ledger",
            skill_or_approach="Social / Persuasion",
            difficulty_class=14,
            relevant_modifier=0,
        ),
        user_message="I try to persuade and bluff my way past Vesper to see the ledger.",
        dice_mode="auto",
        active_speaker_id=npc.id,
    )
    assert npc.id in persuasion_rolls
    assert persuasion_rolls[npc.id].check_role == "contested_reaction"

    # Non-social physical check remains active_attempt
    physical_rolls = resolve_character_dice_checks(
        [npc],
        character_checks=[],
        fallback_trigger=MechanicsTrigger(
            requires_roll=True,
            action_description="Catch the falling crate",
            skill_or_approach="Reflexes",
            difficulty_class=12,
            relevant_modifier=1,
        ),
        user_message="Watch out for the falling crate!",
        dice_mode="auto",
        active_speaker_id=npc.id,
    )
    assert physical_rolls[npc.id].check_role == "active_attempt"

    # /party command keeps active_attempt polarity for party invite normalization
    party_rolls = resolve_character_dice_checks(
        [npc],
        character_checks=[],
        fallback_trigger=MechanicsTrigger(
            requires_roll=True,
            action_description="Persuade Vesper to join the party",
            skill_or_approach="Social / Persuasion",
            difficulty_class=12,
            relevant_modifier=0,
        ),
        user_message="/party invite @Vesper",
        dice_mode="auto",
        active_speaker_id=npc.id,
    )
    assert party_rolls[npc.id].check_role == "active_attempt"


# ---------------------------------------------------------------------------
# CC-F4e: Gossip Attribution & Numeric Age Hygiene
# ---------------------------------------------------------------------------


def test_ccf4e_gossip_rejects_player_transitive_and_unit_age_false_positives(
    empty_repo: CantinaRepository,
) -> None:
    """Player/unlisted speakers, transitive told recipients, Narrator wildcards, and unit numbers do not leak secrets."""
    user = seed_user(empty_repo, username="ccf4e_user")
    world = seed_world(empty_repo, owner_id=user.id)
    alice = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Alice")
    bob = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Bob")

    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Deckard",
            age="28",
            age_is_secret=True,
            lore_entries=[
                PersonaLoreEntry(
                    id="secret_item",
                    title="Secret Obsidian Drive",
                    trait_key="item_secret_key",
                    content="Carries an encrypted Obsidian drive.",
                    trigger_keywords=["obsidian drive"],
                    is_secret=True,
                )
            ],
        ),
        owner_id=user.id,
    )
    loc_id = world.locations[0].id
    st_alice = CharacterStateSnapshot(
        turn_id="t0",
        character_id=alice.id,
        current_location_id=loc_id,
        mood_label="Calm",
        active_want="Watch",
        active_plan="Watch",
        unlocked_persona_keys=["secret_item", "age"],
    )
    st_bob = CharacterStateSnapshot(
        turn_id="t0",
        character_id=bob.id,
        current_location_id=loc_id,
        mood_label="Calm",
        active_want="Listen",
        active_plan="Listen",
        unlocked_persona_keys=[],
    )
    states = {alice.id: st_alice, bob.id: st_bob}

    # 1. Quote spoken by the player ('you said') must NOT credit speaker_id=alice
    assert (
        verify_prose_gossip_exchanges(
            raw_prose='"The obsidian drive is in my pocket," you said calmly.',
            present_characters=[alice, bob],
            all_character_states=states,
            persona_snapshot=persona,
            speaker_id=alice.id,
        )
        == []
    )

    # 2. Quote spoken by unlisted speaker ('the bartender said') must NOT credit speaker_id=alice
    assert (
        verify_prose_gossip_exchanges(
            raw_prose='"Check for the obsidian drive," the bartender said.',
            present_characters=[alice, bob],
            all_character_states=states,
            persona_snapshot=persona,
            speaker_id=alice.id,
        )
        == []
    )

    # 3. Transitive recipient ('he told Alice' / 'he warned Alice') must NOT credit Alice (who holds the secret)
    assert (
        verify_prose_gossip_exchanges(
            raw_prose='"The obsidian drive is hot," he told Alice.',
            present_characters=[alice, bob],
            all_character_states=states,
            persona_snapshot=persona,
            speaker_id=bob.id,
        )
        == []
    )

    # 4. Narrator turn with completely unattributed quote must NOT wildcard-credit Alice
    assert (
        verify_prose_gossip_exchanges(
            raw_prose='"The obsidian drive is missing!"',
            present_characters=[alice, bob],
            all_character_states=states,
            persona_snapshot=persona,
            speaker_id=None,
        )
        == []
    )

    # 5. Ambiguous numeric non-age quantities ('Only 28 credits', "He's 28 meters away") must NOT match age '28'
    assert (
        verify_prose_gossip_exchanges(
            raw_prose='"Only 28 credits left in the till," Alice sighed. "He\'s 28 meters from the door," she added.',
            present_characters=[alice, bob],
            all_character_states=states,
            persona_snapshot=persona,
            speaker_id=alice.id,
        )
        == []
    )

    # 6. Genuine inverted speech tag + genuine contextual age DO still unlock cleanly
    genuine = verify_prose_gossip_exchanges(
        raw_prose='"Watch out, Deckard turned 28 and still packs the obsidian drive," warned Alice.',
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=None,
    )
    traits = {ev.trait_key for ev in genuine}
    assert traits == {"age", "secret_item"}
    assert all(ev.source_character_id == alice.id and ev.recipient_character_id == bob.id for ev in genuine)

    # 7. NPC telling 'you' ('she told you') still attributes to speaker_id=alice.id
    told_you = verify_prose_gossip_exchanges(
        raw_prose='"The obsidian drive is hidden," she told you.',
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=alice.id,
    )
    assert [ev.trait_key for ev in told_you] == ["secret_item"]
    assert told_you[0].source_character_id == alice.id
    assert told_you[0].recipient_character_id == bob.id
