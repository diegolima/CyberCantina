"""End-to-end pipeline unit & integration tests for first-class remote_comms tier (Phases 1-5)."""

from __future__ import annotations

from collections.abc import Sequence
import random
from types import SimpleNamespace
from typing import Any

import pytest

from app.db.repository import CantinaRepository
from app.engine.appointment_extractor import extract_and_apply_dialogue_appointments
from app.engine.char_agent.remote_comms import run_remote_character_post_turn_agent
from app.engine.cognition.runner import run_phase3_multi_cognition
from app.engine.llm_client import llm_client
from app.engine.mentions import (
    MAX_REMOTE_COMMS_TARGETS_PER_TURN,
    decompose_user_message,
    filter_user_message_for_character,
    format_overheard_remote_speech,
)
from app.engine.phase1_pre import run_phase1_pre_analysis
from app.engine.phase2_context import (
    assemble_four_zone_messages,
    build_zone4_remote_comms_block,
    recall_memories_for_remote_targets,
    resolve_phase2_turn_context,
    resolve_remote_comms_targets,
)
from app.engine.phase4_prose import build_offline_simulated_prose
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.routers.campaign_routes.turn_exec.phase4_stream import (
    _build_primary_participant_snapshots,
)
from app.schemas.character import CharacterRecord, CognitionBlock, MemoryShard
from app.schemas.party import AppointmentEntry, MovementPlan
from app.schemas.turn import (
    CharacterAgentDelta,
    CharacterCheckSpec,
    CharacterChoiceOption,
    CharacterChoiceSet,
    Phase3ProgressEvent,
    PreTurnAnalysis,
    PreTurnLLMOutput,
    RelationalEventSpec,
    WorldPostTurnDelta,
    build_remote_character_agent_json_schema,
)
from app.schemas.world import LocationProp
from tests.factories import seed_character, seed_minimal_scenario


def _seed_remote_cast(
    repo: CantinaRepository,
    *,
    num_remote: int = 2,
) -> tuple[Any, Any, Any, list[CharacterRecord], CharacterRecord]:
    """Seed a multi-location world with local bystander + N off-site remote characters."""
    scenario = seed_minimal_scenario(repo, character_name="Kira Vance", with_shards=True)
    world = scenario.world
    loc_bar = next(loc for loc in world.locations if loc.is_starting_location)
    loc_clinic = next(loc for loc in world.locations if loc.id != loc_bar.id)

    remote_chars = [
        seed_character(
            repo,
            owner_id=scenario.user.id,
            world_id=world.id,
            name=name,
            temperament="calm",
            equipped=["Encrypted Commlink"],
            inventory=["Medkit"],
            memory_shards=[
                MemoryShard(
                    id=f"mem_rem_{idx}",
                    title="Secret Vault Access",
                    content="Remembers the old vault override code 4419.",
                    keywords=["vault", "override"],
                )
            ],
        )
        for idx, name in enumerate(
            ["Nyx Holloway", "Jax Mercer", "Rhea Sol", "Orin Vale", "Tala Voss"][:num_remote],
            start=1,
        )
    ]
    all_chars = [scenario.character, *remote_chars]
    char_locs: dict[str, str] = {scenario.character.id: loc_bar.id}
    for rc in remote_chars:
        char_locs[rc.id] = loc_clinic.id
    camp = repo.create_campaign(
        name="Remote Comms Campaign",
        world_id=world.id,
        character_id=scenario.character.id,
        character_ids=[c.id for c in all_chars],
        character_locations=char_locs,
    )
    return scenario, camp, loc_bar, remote_chars, scenario.character


def test_mentions_remote_gating_3_target_cap_and_overheard_isolation(
    empty_repo: CantinaRepository,
) -> None:
    """Verify allow_remote_mentions=False, 3-target cap overflow, and overheard speech filtering."""
    _scen, _camp, _loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=4)
    msg = (
        'I lean on the bar.\n'
        '@Nyx Holloway: "Check Sector 4 now." (private static crackling in Nyx headset)\n'
        '@Jax Mercer: "Hold the dock."\n'
        '@Rhea Sol: "Watch the roof."\n'
        '@Orin Vale: "Stay on standby."'
    )
    disabled_decomp = decompose_user_message(
        msg, [kira, *remotes], present_character_ids={kira.id}, allow_remote_mentions=False
    )
    assert disabled_decomp.remote_whispers == []
    assert "@Nyx Holloway:" in disabled_decomp.public_text

    enabled_decomp = decompose_user_message(
        msg, [kira, *remotes], present_character_ids={kira.id}, allow_remote_mentions=True
    )
    selected, overflow = resolve_remote_comms_targets(
        enabled_decomp, [kira, *remotes], {kira.id}, max_targets=MAX_REMOTE_COMMS_TARGETS_PER_TURN
    )
    assert [c.name for c in selected] == ["Nyx Holloway", "Jax Mercer", "Rhea Sol"]
    assert overflow == ["Orin Vale"]

    overheard = format_overheard_remote_speech(
        enabled_decomp,
        remote_character_ids={c.id for c in selected},
    )
    assert '"Check Sector 4 now."' in overheard
    assert "private static crackling" not in overheard

    filtered_for_bystander = filter_user_message_for_character(
        msg,
        target_character_id=kira.id,
        campaign_characters=[kira, *remotes],
        present_character_ids={kira.id},
    )
    assert '"Check Sector 4 now."' in filtered_for_bystander
    assert "private static crackling" not in filtered_for_bystander


@pytest.mark.asyncio
async def test_phase1_verbal_social_remote_rolls_filter_physical_and_keep_choice_local(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 1 grants verbal/social rolls on remote targets (solo & occupied) and strips physical checks."""
    scen, camp, loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=2)
    nyx, jax = remotes[0], remotes[1]
    bundle = empty_repo.get_campaign_state_bundle(camp.id)

    async def fake_p1(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        assert response_model is PreTurnLLMOutput
        return PreTurnLLMOutput(
            user_sentiment="tense",
            subtext_interpretation="Persuading Nyx over comms while stealth-checking Jax.",
            active_speaker_id=kira.id,
            speaker_order=[kira.id],
            character_checks=[
                CharacterCheckSpec(
                    character_id=nyx.id,
                    requires_roll=True,
                    check_role="active_attempt",
                    skill_or_approach="Social / Persuasion",
                    difficulty_class=14,
                    action_description="Convince Nyx over encrypted comm to open the gate",
                ),
                CharacterCheckSpec(
                    character_id=jax.id,
                    requires_roll=True,
                    check_role="active_attempt",
                    skill_or_approach="Physical / Stealth",
                    difficulty_class=15,
                    action_description="Sneak past guards",
                ),
            ],
            memory_search_queries=["gate override"],
        )

    monkeypatch.setattr(llm_client, "complete_structured", fake_p1)

    msg = '@Nyx Holloway: "Open the dock gate for me."\n@Jax Mercer: "Sneak inside now."'
    decomp_occ = decompose_user_message(
        msg, [kira, nyx, jax], present_character_ids={kira.id}, allow_remote_mentions=True
    )
    occ_res = await run_phase1_pre_analysis(
        user_message=msg,
        character=kira,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        known_entities=["Nyx Holloway", "Jax Mercer"],
        dice_mode="forced",
        present_characters=[kira],
        decomposed_message=decomp_occ,
        remote_characters=[nyx, jax],
        remote_overflow_names=["Orin Vale"],
        rng=random.Random(42),
    )
    assert nyx.id in occ_res.character_rolls
    assert jax.id not in occ_res.character_rolls
    assert occ_res.remote_comms_character_ids == [nyx.id, jax.id]
    assert occ_res.remote_comms_overflow_names == ["Orin Vale"]
    assert occ_res.active_speaker_id == kira.id
    assert occ_res.speaker_order == [kira.id]

    choice_sets = {
        kira.id: CharacterChoiceSet(
            character_id=kira.id,
            options=[CharacterChoiceOption(option_id="opt1", label="Hold fire", gate="success_plus")],
        )
    }
    solo_msg = '@Nyx Holloway: "Please send the key."\n@Jax Mercer: "Sneak inside now."'
    solo_decomp = decompose_user_message(
        solo_msg,
        [kira, nyx, jax],
        present_character_ids=set(),
        allow_remote_mentions=True,
    )
    solo_res = await run_phase1_pre_analysis(
        user_message=solo_msg,
        character=kira,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        known_entities=["Nyx Holloway", "Jax Mercer"],
        dice_mode="forced",
        present_characters=[],
        character_choices=choice_sets,
        decomposed_message=solo_decomp,
        remote_characters=[nyx, jax],
        rng=random.Random(7),
    )
    assert nyx.id in solo_res.character_rolls
    # Jax IS a remote target here, so his stealth check is dropped by the physical-skill filter.
    assert jax.id not in solo_res.character_rolls
    assert solo_res.remote_comms_character_ids == [nyx.id, jax.id]
    assert solo_res.active_speaker_id == "__solo__"
    assert solo_res.speaker_order == []
    assert nyx.id not in solo_res.choice_resolutions
    # Forced solo roll stays the player's own; remote rolls never hijack resolved_roll.
    assert solo_res.resolved_roll is not None
    assert solo_res.resolved_roll.character_id == "__solo__"
    assert solo_res.room_mechanics_rolls() == [solo_res.resolved_roll]


@pytest.mark.asyncio
async def test_phase2_isolated_recall_kv_zone1_invariance_and_zone4_transit(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 2 isolates remote recall queries, keeps Zone 1 byte-identical, and renders transit+medium."""
    scen, camp, loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=1)
    nyx = remotes[0]
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    loc_clinic = next(loc for loc in bundle.visible_locations if loc.id != loc_bar.id)

    seen_queries: list[tuple[str, str | None]] = []

    async def spy_search(
        *,
        queries: Sequence[str],
        character_id: str | None = None,
        **_kwargs: Any,
    ) -> list[Any]:
        for q in queries:
            seen_queries.append((q, character_id))
        return []

    monkeypatch.setattr(empty_repo.vector_store, "search_memories", spy_search)

    msg = 'I wait by the door.\n@Nyx Holloway: "Read back the vault override sequence."'
    decomp = decompose_user_message(
        msg, [kira, nyx], present_character_ids={kira.id}, allow_remote_mentions=True
    )
    pre_turn = PreTurnAnalysis(
        spatial_intent="stay",
        memory_search_queries=["door noise"],
        remote_comms_character_ids=[nyx.id],
    )
    recalled = await recall_memories_for_remote_targets(
        repo=empty_repo,
        world=scen.world,
        campaign_id=camp.id,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=bundle.episodic_chunks,
        remote_characters=[nyx],
        decomposed=decomp,
        all_character_states=bundle.character_states,
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        pre_turn=pre_turn,
        valid_branch_turn_ids={t.id for t in bundle.active_branch_turns},
        episodic_chunk_spans={},
        turn_depth_by_id={t.id: t.depth_index for t in bundle.active_branch_turns},
        working_memory_turns=None,
        rag_top_k=5,
        elevate_user_chars=160,
        elevate_prose_chars=340,
    )
    assert nyx.id in recalled
    nyx_queries = [q for q, cid in seen_queries if cid == nyx.id]
    assert nyx_queries
    assert any("vault override sequence" in q for q in nyx_queries)
    assert not any("door noise" in q for q in nyx_queries)
    assert not any("I wait by the door" in q for q in nyx_queries)

    transit_state = bundle.character_states[nyx.id].model_copy(
        update={
            "movement_plan": MovementPlan(
                mode="routine",
                in_transit=True,
                waypoints=[loc_clinic.id, loc_bar.id],
                target_location_ids=[loc_bar.id],
                scheduled_departure_at="2026-01-01 09:00",
                scheduled_arrival_at="2026-01-01 09:20",
            )
        }
    )
    base_msgs = assemble_four_zone_messages(
        world=scen.world,
        character=kira,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=bundle.episodic_chunks,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        user_message="I wait by the door.",
        present_characters=[kira],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        decomposed_message=decompose_user_message("I wait by the door.", [kira], {kira.id}),
    )
    remote_msgs = assemble_four_zone_messages(
        world=scen.world,
        character=kira,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=bundle.episodic_chunks,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=pre_turn,
        user_message=msg,
        present_characters=[kira],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        decomposed_message=decomp,
        remote_comms_characters=[nyx],
        remote_comms_medium="encrypted commlink",
    )
    assert base_msgs[0]["content"] == remote_msgs[0]["content"]
    z4_remote_block = build_zone4_remote_comms_block(
        remote_characters=[nyx],
        remote_comms_medium="encrypted commlink",
        all_character_states={nyx.id: transit_state},
        established_cognitions={nyx.id: CognitionBlock(feeling="Focused", want="Relay code", plan="Respond briefly.")},
        pre_turn=pre_turn,
        persona_snapshot=bundle.campaign.persona_snapshot,
        active_parties=[],
        world=scen.world,
        campaign_elapsed_minutes=bundle.current_world_snapshot.campaign_elapsed_minutes,
    )
    assert 'medium="encrypted commlink"' in z4_remote_block
    assert f"En route from {loc_clinic.name} to {loc_bar.name}" in z4_remote_block
    assert "encrypted commlink" in remote_msgs[-1]["content"]


@pytest.mark.asyncio
async def test_phase3_solo_and_mixed_remote_cognition_prompt_isolation(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 3 runs in solo room for remote_comms and shields remote prompts from room/bystander leaks."""
    scen, camp, loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=2)
    nyx, jax = remotes[0], remotes[1]
    loc_bar = loc_bar.model_copy(
        update={
            "props": [LocationProp(id="prop-1", name="Hidden Locker Key", description="Under bar", is_hidden=False)]
        }
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id)

    msg = (
        "Public action beside Kira and Hidden Locker Key.\n"
        '@Nyx Holloway: "Send the manifest." (Nyx private static cue)\n'
        '@Jax Mercer: "Stay silent on channel two."'
    )
    decomp = decompose_user_message(msg, [kira, nyx, jax], set(), allow_remote_mentions=True)
    ctx_solo = await resolve_phase2_turn_context(
        repo=empty_repo,
        campaign_id=camp.id,
        world=scen.world,
        branch_turns=bundle.active_branch_turns,
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id, jax.id]),
        user_message=msg,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        present_characters=[],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name, jax.id: jax.name},
        episodic_chunks=bundle.episodic_chunks,
        decomposed_message=decomp,
        remote_comms_characters=[nyx, jax],
        remote_comms_medium="radio",
    )

    captured_prompts: list[str] = []

    async def fake_structured(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is CognitionBlock:
            captured_prompts.append(messages[-1]["content"])
            return CognitionBlock(
                feeling="Alert",
                feeling_tone="determined",
                feeling_intensity="moderate",
                want="Reply on comms",
                plan="Give brief status update.",
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", fake_structured)

    events: list[Phase3ProgressEvent] = []

    async def collect(ev: Phase3ProgressEvent) -> None:
        events.append(ev)

    cogs = await run_phase3_multi_cognition(context=ctx_solo, on_progress=collect)
    start_ev = next(e for e in events if e.event == "phase3_start")
    assert {r.character_id: r.role for r in start_ev.roster} == {
        nyx.id: "remote_comms",
        jax.id: "remote_comms",
    }
    assert nyx.id in cogs and not cogs[nyx.id].skipped
    # Assert on the prompts the runner actually sent (one per remote target).
    assert len(captured_prompts) == 2
    nyx_prompt = next(p for p in captured_prompts if "Send the manifest." in p)
    jax_prompt = next(p for p in captured_prompts if "Stay silent on channel two" in p)
    assert nyx_prompt is not jax_prompt
    for leaked in ("Public action beside Kira", "Hidden Locker Key", "Stay silent on channel two"):
        assert leaked not in nyx_prompt
    for leaked in ("Public action beside Kira", "Hidden Locker Key", "Send the manifest."):
        assert leaked not in jax_prompt
    assert "radio" in nyx_prompt

    decomp_mix = decompose_user_message(
        'I glance at Kira.\n@Nyx Holloway: "Meet at Pier 9." (quiet beep only Nyx hears)',
        [kira, nyx],
        present_character_ids={kira.id},
        allow_remote_mentions=True,
    )
    ctx_mix = await resolve_phase2_turn_context(
        repo=empty_repo,
        campaign_id=camp.id,
        world=scen.world,
        branch_turns=bundle.active_branch_turns,
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            active_speaker_id=kira.id,
            speaker_order=[kira.id],
            remote_comms_character_ids=[nyx.id],
        ),
        user_message=decomp_mix.raw_message,
        active_location=loc_bar,
        neighbors=bundle.neighbor_locations,
        present_characters=[kira],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        episodic_chunks=bundle.episodic_chunks,
        decomposed_message=decomp_mix,
        remote_comms_characters=[nyx],
        remote_comms_medium="radio",
    )
    captured_local: list[str] = []

    async def spy_local_structured(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        captured_local.append(messages[-1]["content"])
        return CognitionBlock(feeling="Attentive", want="Listen", plan="Watch the call.")

    monkeypatch.setattr(llm_client, "complete_structured", spy_local_structured)
    await run_phase3_multi_cognition(context=ctx_mix)
    assert len(captured_local) == 2
    kira_prompt = next(p for p in captured_local if "Shared Scene Action" in p)
    assert '"Meet at Pier 9."' in kira_prompt
    assert "quiet beep only Nyx hears" not in kira_prompt
    nyx_mixed_prompt = next(p for p in captured_local if p is not kira_prompt)
    assert "Meet at Pier 9." in nyx_mixed_prompt
    assert "I glance at Kira" not in nyx_mixed_prompt


def test_phase4_solo_offline_prose_and_provisional_primary_remote_snapshot(
    empty_repo: CantinaRepository,
) -> None:
    """Phase 4 solo offline prose renders comms reply and snapshots preserve remote primary location."""
    scen, camp, loc_bar, _remotes, kira = _seed_remote_cast(empty_repo, num_remote=1)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    loc_clinic = next(loc for loc in bundle.visible_locations if loc.id != loc_bar.id)

    pre_turn = PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[kira.id])
    prose = build_offline_simulated_prose(
        user_message='@Kira Vance: "Status?"',
        character=kira,
        previous_state=bundle.character_states[kira.id],
        active_location=loc_clinic,
        neighbors=[],
        recalled_items=[],
        pre_turn=pre_turn,
        present_characters=[],
        is_solo=True,
        remote_comms_characters=[kira],
        remote_comms_medium="encrypted commlink",
    )
    assert "encrypted commlink" in prose and kira.name in prose

    # Simulate solo turn at loc_clinic calling primary_character Kira who is off-site at loc_bar
    remote_cog = CognitionBlock(
        feeling="Focused",
        feeling_tone="determined",
        feeling_intensity="high",
        want="Verify dock perimeter",
        plan="Maintain radio silence until green light.",
    )
    ctx_bundle = SimpleNamespace(
        all_character_states={
            kira.id: bundle.character_states[kira.id].model_copy(update={"current_location_id": loc_bar.id})
        }
    )
    fake_ctx = SimpleNamespace(
        character=kira,
        context_bundle=ctx_bundle,
        prev_char_state=bundle.character_states[kira.id],
        established_cognitions={kira.id: remote_cog},
        is_solo=True,
        is_narrator=False,
        pre_turn=pre_turn,
        active_location=loc_clinic,
        present_char_ids=set(),
        primary_true_loc_id=loc_bar.id,
    )
    snap, _canonical = _build_primary_participant_snapshots(
        fake_ctx,  # type: ignore[arg-type]
        new_turn_id="turn_solo_remote_p4",
        parent_elapsed=15,
        final_cognition=CognitionBlock(skipped=True),
        is_sentinel_scene=True,
    )
    assert snap.current_location_id == loc_bar.id
    assert snap.active_want == "Verify dock perimeter"
    assert snap.mood_label == "Focused"


@pytest.mark.asyncio
async def test_phase5_remote_character_agent_locks_and_clerk_solo_reconciliation(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 5 remote clerk updates CARE/memories/recap and hard-locks inventory/location/stances/bystanders."""
    _scen, camp, loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=1)
    nyx = remotes[0]
    bundle0 = empty_repo.get_campaign_state_bundle(camp.id)
    loc_clinic = next(loc for loc in bundle0.visible_locations if loc.id != loc_bar.id)

    # First verify run_remote_character_post_turn_agent hard-locks forbidden fields directly
    async def rogue_remote_delta(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(
                mood_label="Wary but helpful",
                affect_tone="warm",
                affect_intensity="moderate",
                updated_want="Track the courier convoy",
                updated_plan="Keep encrypted line open",
                updated_arc_objective="Secure safe passage",
                remote_comms_recap="Agreed to relay convoy coordinates over encrypted comm.",
                items_equipped=["Medkit"],
                items_unequipped=["Encrypted Commlink"],
                items_obtained=["Laser Pistol"],
                items_removed=["Medkit"],
                location_transition="follow_user",
                target_location_id=loc_bar.id,
                stance_updates={"player": "hostile", kira.id: "betrayed"},
                persona_secrets_disclosed_to={"player": ["secret_k"]},
                relational_events=[
                    RelationalEventSpec(
                        target="user",
                        warmth_shift="mild_pos",
                        trust_shift="mild_pos",
                        note="Helpful emergency call",
                    ),
                    RelationalEventSpec(
                        target=kira.id,
                        warmth_shift="strong_neg",
                        trust_shift="strong_neg",
                        note="Peer leak attempt",
                    ),
                ],
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", rogue_remote_delta)
    turn_solo = empty_repo.save_turn_node(
        turn_id="turn_solo_remote_1",
        campaign_id=camp.id,
        parent_turn_id=bundle0.active_branch_turns[-1].id,
        depth_index=1,
        user_message='@Nyx Holloway: "Thank you for helping me track the convoy."',
        actor_id="__solo__",
        raw_prose='*Radio static clicks.* "Nyx Holloway: Convoy coordinates sent."',
        cognition=CognitionBlock(skipped=True),
        cognitions={nyx.id: CognitionBlock(feeling="Helpful", want="Assist", plan="Send data.")},
        cognition_character_names={nyx.id: nyx.name},
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        world_snapshot=bundle0.current_world_snapshot.model_copy(
            update={"turn_id": "turn_solo_remote_1", "active_location_id": loc_bar.id}
        ),
        character_state=bundle0.character_states[kira.id].model_copy(
            update={"turn_id": "turn_solo_remote_1", "current_location_id": loc_clinic.id}
        ),
        extra_character_states=[
            bundle0.character_states[nyx.id].model_copy(update={"turn_id": "turn_solo_remote_1"})
        ],
        recalled_items=[],
    )
    nyx_locked = await run_remote_character_post_turn_agent(
        character=nyx,
        prev_state=bundle0.character_states[nyx.id],
        completed_turn=turn_solo,
        active_location=loc_bar,
        location_label=f"Off-site at {loc_clinic.name}",
        all_participants=[kira, nyx],
        active_shards=[],
        is_mixed_room=False,
        remote_comms_medium="encrypted comm",
    )
    assert nyx_locked.items_equipped == []
    assert nyx_locked.items_unequipped == []
    assert nyx_locked.items_obtained == []
    assert nyx_locked.items_removed == []
    assert nyx_locked.location_transition == "stay_here"
    assert nyx_locked.target_location_id is None
    assert kira.id not in nyx_locked.stance_updates
    assert [ev.target.lower() for ev in nyx_locked.relational_events] == ["user"]
    assert nyx_locked.persona_secrets_disclosed_to == {}
    remote_schema = build_remote_character_agent_json_schema()
    remote_schema_props = remote_schema["properties"]
    assert "persona_secrets_disclosed_to" not in remote_schema_props
    assert "items_equipped" not in remote_schema_props
    assert "remote_comms_recap" in remote_schema["required"]
    assert nyx_locked.remote_comms_recap == "Agreed to relay convoy coordinates over encrypted comm."

    # Full solo-room clerk run: verifies CARE remote_comm update + recap + names + off-site loc preserved
    async def clerk_and_remote_llm(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=4, transition_type="stay")
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(
                mood_label="Steadfast ally",
                affect_tone="warm",
                affect_intensity="moderate",
                updated_want="Monitor sector channel",
                remote_comms_recap="Confirmed sector clearance over radio.",
                relational_events=[
                    RelationalEventSpec(
                        target="user",
                        warmth_shift="strong_pos",
                        trust_shift="strong_pos",
                        note="Trusted radio ally",
                    )
                ],
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", clerk_and_remote_llm)
    updated_turn, _chunks = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=_scen.world.id,
        character=kira,
        completed_turn=turn_solo,
        active_location=loc_bar,
        neighbors=bundle0.neighbor_locations,
        present_characters=[],
        all_participants=[kira, nyx],
    )
    assert updated_turn.post_turn is not None
    assert updated_turn.post_turn.character_names.get(nyx.id) == nyx.name
    assert updated_turn.post_turn.remote_comms_recaps.get(nyx.id) == "Confirmed sector clearance over radio."
    b_after = empty_repo.get_campaign_state_bundle(camp.id)
    nyx_after = b_after.character_states[nyx.id]
    assert nyx_after.current_location_id == loc_clinic.id
    assert nyx_after.care_state is not None
    eff_player_id = b_after.campaign.persona_character_id or "user"
    assert nyx_after.care_state.relations[eff_player_id].trust > 0.08
    assert nyx_after.active_want == "Monitor sector channel"


@pytest.mark.asyncio
async def test_appointment_extractor_remote_comms_scheduling_and_no_bystander_mirror(
    empty_repo: CantinaRepository,
) -> None:
    """Remote comms appointments schedule cleanly on solo/mixed turns without ending ongoing or mirroring bystanders."""
    _scen, camp, loc_bar, remotes, kira = _seed_remote_cast(empty_repo, num_remote=1)
    nyx = remotes[0]
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    loc_clinic = next(loc for loc in bundle.visible_locations if loc.id != loc_bar.id)

    class SpyApptLLM:
        def __init__(self, ops: list[Any]) -> None:
            self.ops = ops
            self.prompts: list[str] = []

        async def complete_structured(
            self, messages: list[dict[str, str]], response_model: type[Any], **_: Any
        ) -> Any:
            self.prompts.append(messages[-1]["content"])
            return response_model(operations=self.ops)

    from app.engine.appointment_extractor import AppointmentExtractionOp

    solo_llm = SpyApptLLM(
        [
            AppointmentExtractionOp(
                op="add",
                explicitly_agreed=True,
                unit_kind="character",
                unit_id=nyx.id,
                scheduled_arrival_at="2026-01-01 12:00",
                location_id=loc_clinic.id,
                label="Debrief on dock",
                meeting_with=["player"],
            )
        ]
    )
    res_solo = await extract_and_apply_dialogue_appointments(
        world_timestamp="2026-01-01 08:00",
        user_message='@Nyx Holloway: "Let us meet at noon at the clinic to debrief."',
        turn_prose='"See you at noon."',
        edges=bundle.visible_edges,
        allowed_locations=bundle.visible_locations,
        co_present_characters=[],
        character_states=bundle.character_states,
        co_present_npc_parties=[],
        player_location_id=loc_bar.id,
        llm_client_override=solo_llm,
        known_characters=[kira, nyx],
        remote_comms_characters=[nyx],
    )
    assert res_solo.source == "llm"
    assert "[Remote Comms — Off-site]" in solo_llm.prompts[0]
    assert nyx.id in res_solo.updated_char_plans
    assert len(res_solo.updated_char_plans[nyx.id].appointments) == 1  # type: ignore[union-attr]
    assert kira.id not in res_solo.updated_char_plans

    # Remote-only end_only must skip even if remote character has an ongoing local appointment
    states_with_ongoing = dict(bundle.character_states)
    states_with_ongoing[nyx.id] = states_with_ongoing[nyx.id].model_copy(
        update={
            "movement_plan": MovementPlan(
                appointments=[
                    AppointmentEntry(
                        id="appt_ongoing",
                        location_id=loc_clinic.id,
                        scheduled_arrival_at="2026-01-01 08:00",
                        status="ongoing",
                        label="Clinic shift",
                    )
                ]
            )
        }
    )
    res_end_only = await extract_and_apply_dialogue_appointments(
        world_timestamp="2026-01-01 08:10",
        user_message='@Nyx Holloway: "Gotta go, wrap up our meeting now."',
        turn_prose='"Wrapping up."',
        edges=bundle.visible_edges,
        allowed_locations=bundle.visible_locations,
        co_present_characters=[],
        character_states=states_with_ongoing,
        co_present_npc_parties=[],
        player_location_id=loc_bar.id,
        end_only=True,
        llm_client_override=solo_llm,
        known_characters=[kira, nyx],
        remote_comms_characters=[nyx],
    )
    assert res_end_only.source == "skipped_prefilter"
