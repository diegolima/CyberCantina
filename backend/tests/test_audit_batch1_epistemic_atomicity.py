"""Batch 1 Audit Regression Tests — CC-01 through CC-05 and CC-11."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.clerk.episodic import (
    summarize_turn_chunk,
    summarize_turn_chunk_structured,
)
from app.engine.clerk.gossip import verify_prose_gossip_exchanges
from app.engine.context.assembler import assemble_four_zone_messages
from app.engine.llm_client import llm_client
from app.routers import campaigns as campaigns_facade
from app.schemas.character import (
    BaselinePsyche,
    CharacterObjective,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.persona import (
    PersonaCreatePayload,
    PersonaItemInstance,
    PersonaLoreEntry,
)
from app.schemas.turn import (
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNodeDraft
from tests.factories import seed_campaign, seed_character, seed_linear_world, seed_user, seed_world


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        ev_data = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                ev_data = line[len("data:") :].strip()
        if ev_name:
            events.append((ev_name, json.loads(ev_data)))
    return events


def test_cc01_phase5_failure_preserves_arc_objective_restores_canonical_and_retries(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-01: Phase 5 failure preserves arc_objective, reverts provisional CARE, and retry-phase5 finalizes."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("cc01_user", role="admin")
    client.headers.update(headers)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    world = seed_world(repo, owner_id=user_id)
    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Mara Objective",
            tagline="Stubborn courier",
            core_persona="Never abandons a contract.",
            initial_message="We leave before dawn.",
            baseline_psyche=BaselinePsyche(
                mood_label="Focused",
                valence=0.1,
                arousal=0.4,
                core_drive="Deliver the sealed case",
                core_fear="Failing a client",
                default_want="Verify the delivery route",
                default_plan="Check exits before departing.",
                default_objective=CharacterObjective(
                    summary="Deliver the sealed case to Sector 9",
                    deadline_cue="before curfew",
                ),
            ),
        ),
        owner_id=user_id,
        world_id=world.id,
    )
    camp_res = client.post(
        "/api/campaigns",
        json={
            "name": "CC01 Campaign",
            "world_id": world.id,
            "character_id": char.id,
            "character_ids": [char.id],
        },
    )
    assert camp_res.status_code == 200
    camp_id = camp_res.json()["campaign"]["id"]

    async def _fake_phase1(*args, **kwargs):
        return PreTurnAnalysis(
            user_sentiment="direct",
            subtext_interpretation="checking readiness",
            active_speaker_id=char.id,
            speaker_order=[char.id],
        )

    async def _fake_phase3(*args, **kwargs):
        return {
            char.id: CognitionBlock(
                recall="Keep the case safe.",
                feeling="Agitated and defensive.",
                tone="hostile",
                intensity="high",
                agency="pressured",
                threat="high",
                coping="strained",
                want="Verify the route before stepping out.",
                plan="- Check the alley exit.",
            )
        }

    async def _fake_phase4(*args, **kwargs):
        yield {
            "event": "prose_delta",
            "data": {"delta": '*Mara checks the latches.* "Still sealed."'},
        }
        yield {
            "event": "actor_finished",
            "data": {
                "cognition": (await _fake_phase3())[char.id].model_dump(),
                "raw_prose": '*Mara checks the latches.* "Still sealed."',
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
        json={"user_message": "Are we ready to move?"},
    ) as resp:
        assert resp.status_code == 200
        body = resp.read().decode("utf-8")

    events = _parse_sse_events(body)
    event_names = [e[0] for e in events]
    assert "turn_saved" in event_names
    assert "error" in event_names
    assert "phase5_complete" not in event_names

    bundle_failed = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    turn1 = bundle_failed.active_branch_turns[-1]
    assert turn1.post_turn is None
    assert turn1.telemetry is not None and turn1.telemetry.phase5_pending is True
    # arc_objective must survive intact and provisional CARE must be reverted to canonical non-provisional
    assert turn1.character_state.arc_objective is not None
    assert turn1.character_state.arc_objective.summary == "Deliver the sealed case to Sector 9"
    assert turn1.character_state.care_state is not None
    assert turn1.character_state.care_state.is_provisional is False
    assert turn1.character_state.mood_label == "Focused"

    # Now restore Clerk and call retry-phase5
    from app.engine.phase5_clerk import run_phase5_post_turn_clerk as real_phase5

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", real_phase5)

    retry_res = client.post(f"/api/campaigns/{camp_id}/turns/{turn1.id}/retry-phase5")
    assert retry_res.status_code == 200
    bundle_retried = retry_res.json()
    retried_turn = bundle_retried["active_branch_turns"][-1]
    assert retried_turn["id"] == turn1.id
    assert retried_turn["post_turn"] is not None
    assert retried_turn["telemetry"]["phase5_pending"] is False
    assert retried_turn["character_state"]["arc_objective"]["summary"] == "Deliver the sealed case to Sector 9"

    # Second retry is idempotent
    calls = 0

    async def _counting_phase5(*args, **kwargs):
        nonlocal calls
        calls += 1
        return await real_phase5(*args, **kwargs)

    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", _counting_phase5)
    retry_again = client.post(f"/api/campaigns/{camp_id}/turns/{turn1.id}/retry-phase5")
    assert retry_again.status_code == 200
    assert calls == 0


@pytest.mark.asyncio
async def test_cc02_compacted_episodic_chunk_filters_by_chunk_witnesses(
    empty_repo: CantinaRepository,
) -> None:
    """CC-02: Compacted episodic_chunk recall checks chunk witnesses, not compaction-turn anchor_turn_id."""
    user = seed_user(empty_repo, user_id="u_cc02")
    world, locs = seed_linear_world(empty_repo, owner_id=user.id)
    alice = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Alice")
    bob = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Bob")
    camp = seed_campaign(
        empty_repo,
        world_id=world.id,
        character_id=alice.id,
        character_ids=[alice.id, bob.id],
        owner_id=user.id,
    )

    t0 = empty_repo.get_turn_node(camp.active_leaf_turn_id)
    # Turn 1: only Alice is in locs[0]; Bob is in locs[1]
    ws1 = WorldStateSnapshot(
        turn_id="t1_cc02",
        world_timestamp="2026-01-01 09:00",
        active_location_id=locs[0].id,
    )
    st_a1 = CharacterStateSnapshot(
        turn_id="t1_cc02",
        character_id=alice.id,
        current_location_id=locs[0].id,
        mood_label="Alert",
        active_want="Watch",
        active_plan="Observe",
    )
    st_b1 = CharacterStateSnapshot(
        turn_id="t1_cc02",
        character_id=bob.id,
        current_location_id=locs[1].id,
        mood_label="Calm",
        active_want="Wait",
        active_plan="Stay put",
    )
    empty_repo.save_turn_node(
        turn_id="t1_cc02",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Alice inspects the vault code 7749.",
        actor_id=alice.id,
        raw_prose="Alice memorizes vault code 7749.",
        cognition=CognitionBlock(recall="Vault", feeling="Alert", want="Remember", plan="Note 7749"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=ws1,
        character_state=st_a1,
        extra_character_states=[st_b1],
        recalled_items=[],
    )

    # Turn 19: Alice left for locs[1], ONLY Bob is present in locs[0] when compaction runs
    ws19 = WorldStateSnapshot(
        turn_id="t19_cc02",
        world_timestamp="2026-01-01 10:00",
        active_location_id=locs[0].id,
    )
    st_a19 = st_a1.model_copy(update={"turn_id": "t19_cc02", "current_location_id": locs[1].id})
    st_b19 = st_b1.model_copy(update={"turn_id": "t19_cc02", "current_location_id": locs[0].id})
    empty_repo.save_turn_node(
        turn_id="t19_cc02",
        campaign_id=camp.id,
        parent_turn_id="t1_cc02",
        depth_index=19,
        user_message="Bob steps into the vault room.",
        actor_id=bob.id,
        raw_prose="Bob looks around the empty room.",
        cognition=CognitionBlock(recall="Room", feeling="Curious", want="Look", plan="Scan"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=ws19,
        character_state=st_b19,
        extra_character_states=[st_a19],
        recalled_items=[],
    )

    # Save episodic chunk for Turn 1 (witnessed ONLY by Alice) anchored to leaf Turn 19
    chunk = await empty_repo.asave_episodic_chunk(
        campaign_id=camp.id,
        world_id=world.id,
        character_id=None,
        start_turn_depth=1,
        end_turn_depth=1,
        leaf_turn_id="t19_cc02",
        title="Vault Code Discovery",
        synopsis_text="Alice discovered vault code 7749.",
        summary_text="Alice discovered the secret vault code 7749 alone.",
        keywords=["vault", "7749"],
        witness_character_ids=[alice.id],
        salience_score=8,
    )

    valid_turns = {t0.id, "t1_cc02", "t19_cc02"}
    # Querying with ONLY Bob present: Bob must NOT retrieve Alice's chunk (neither in shared nor by_character)
    bob_bundle = await empty_repo.vector_store.search_memories_for_characters(
        queries=["vault code 7749"],
        mentioned_entities=["vault"],
        world_id=world.id,
        campaign_id=camp.id,
        character_ids=[bob.id],
        valid_branch_turn_ids=valid_turns,
        character_witnessed_turn_ids={bob.id: {t0.id, "t19_cc02"}},
        episodic_chunk_witnesses={chunk.id: {alice.id}},
        top_k=4,
    )
    assert all(m.id != chunk.id for m in bob_bundle.shared_scene_items)
    assert all(m.id != chunk.id for m in bob_bundle.by_character[bob.id])

    # Querying for Alice (even though Alice wasn't present at Turn 19): Alice MUST retrieve her chunk
    alice_bundle = await empty_repo.vector_store.search_memories_for_characters(
        queries=["vault code 7749"],
        mentioned_entities=["vault"],
        world_id=world.id,
        campaign_id=camp.id,
        character_ids=[alice.id],
        valid_branch_turn_ids=valid_turns,
        character_witnessed_turn_ids={alice.id: {t0.id, "t1_cc02"}},
        top_k=4,
    )
    assert any(m.id == chunk.id for m in alice_bundle.by_character[alice.id])
    assert any(m.id == chunk.id for m in alice_bundle.shared_scene_items)


@pytest.mark.asyncio
async def test_cc03_episodic_summarizers_strip_other_character_whispers(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-03: Zone 2 episodic summarizers sanitize whispers directed to any campaign participant."""
    user = seed_user(empty_repo, user_id="u_cc03")
    world = seed_world(empty_repo, owner_id=user.id)
    alice = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Alice")
    bob = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Bob")

    turn = TurnNodeRecord(
        id="t_cc03",
        campaign_id="camp_cc03",
        parent_turn_id=None,
        depth_index=1,
        user_message='I pour tea.\n@Bob: *you sense a hidden blade* "Careful."',
        actor_id=alice.id,
        raw_prose="Alice pours the tea.",
        cognition=CognitionBlock(recall="Tea", feeling="Calm", want="Pour", plan="- Pour tea"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=WorldStateSnapshot(
            turn_id="t_cc03",
            world_timestamp="2026-01-01 09:00",
            active_location_id=world.locations[0].id,
        ),
        character_state=CharacterStateSnapshot(
            turn_id="t_cc03",
            character_id=alice.id,
            current_location_id=world.locations[0].id,
            mood_label="Calm",
            active_want="Pour",
            active_plan="Pour tea",
        ),
        created_at="2026-01-01T09:00:00Z",
    )

    captured_prompts: list[str] = []

    async def _spy_complete_text(messages, **kwargs):
        captured_prompts.append(messages[-1]["content"])
        return "Alice poured tea while Bob spoke cautiously."

    async def _spy_complete_structured(messages, schema_cls, **kwargs):
        captured_prompts.append(messages[-1]["content"])
        return schema_cls(
            title="Tea Service",
            synopsis_text="Alice poured tea.",
            summary_text="Alice poured tea while Bob spoke cautiously.",
            keywords=["tea"],
        )

    monkeypatch.setattr(llm_client, "complete_text", _spy_complete_text)
    monkeypatch.setattr(llm_client, "complete_structured", _spy_complete_structured)

    name_map = {alice.id: alice.name, bob.id: bob.name}
    await summarize_turn_chunk([turn], alice, character_name_map=name_map)
    await summarize_turn_chunk_structured([turn], alice, character_name_map=name_map)
    assert len(captured_prompts) == 2
    for prompt in captured_prompts:
        assert "hidden blade" not in prompt
        assert '"Careful."' in prompt

    # Deterministic fallback path must also strip Bob's private sensory whisper
    async def _failing_complete_text(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(llm_client, "complete_text", _failing_complete_text)
    fallback_summary = await summarize_turn_chunk([turn], alice, character_name_map=name_map)
    assert "hidden blade" not in fallback_summary


def test_cc04_zone3_working_memory_strips_whispers_to_departed_character(
    empty_repo: CantinaRepository,
) -> None:
    """CC-04: Zone 3 strips @Bob whispers for Alice even after Bob leaves the room on Turn 2."""
    user = seed_user(empty_repo, user_id="u_cc04")
    world, locs = seed_linear_world(empty_repo, owner_id=user.id)
    alice = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Alice")
    bob = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Bob")

    t1 = TurnNodeRecord(
        id="t1_cc04",
        campaign_id="camp_cc04",
        parent_turn_id=None,
        depth_index=1,
        user_message="Everyone looks at the table.\n@Bob: *you spot poison in the cup*",
        actor_id=alice.id,
        raw_prose="Alice glances at the table.",
        cognition=CognitionBlock(recall="Table", feeling="Neutral", want="Look", plan="- Look"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=WorldStateSnapshot(
            turn_id="t1_cc04",
            world_timestamp="2026-01-01 09:00",
            active_location_id=locs[0].id,
        ),
        character_state=CharacterStateSnapshot(
            turn_id="t1_cc04",
            character_id=alice.id,
            current_location_id=locs[0].id,
            mood_label="Neutral",
            active_want="Look",
            active_plan="Look",
        ),
        character_states={
            alice.id: CharacterStateSnapshot(
                turn_id="t1_cc04",
                character_id=alice.id,
                current_location_id=locs[0].id,
                mood_label="Neutral",
                active_want="Look",
                active_plan="Look",
            ),
            bob.id: CharacterStateSnapshot(
                turn_id="t1_cc04",
                character_id=bob.id,
                current_location_id=locs[0].id,
                mood_label="Alert",
                active_want="Watch",
                active_plan="Watch",
            ),
        },
        created_at="2026-01-01T09:00:00Z",
    )

    # Turn 2: Bob has moved to locs[1]; only Alice is present in locs[0]
    messages = assemble_four_zone_messages(
        world=world,
        character=alice,
        branch_turns=[t1],
        episodic_chunks=[],
        active_location=locs[0],
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        user_message="What do you think?",
        present_characters=[alice],
        character_name_map={alice.id: alice.name, bob.id: bob.name},
    )
    joined = "\n".join(m["content"] for m in messages)
    assert "Everyone looks at the table." in joined
    assert "poison in the cup" not in joined


def test_cc05_first_person_pov_uses_primary_character_private_recall(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CC-05: In first_person mode when Bob speaks while Alice is present, Zone 4 uses Alice's private shards."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("cc05_user", role="admin")
    client.headers.update(headers)

    world = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub Room",
                summary="Quiet hub.",
                description="Stone hearth.",
                is_starting_location=True,
                is_hub=True,
                starting_message="The fire crackles.",
            )
        ],
    )
    alice = seed_character(repo, world_id=world.id, owner_id=user_id, name="Alice")
    bob = seed_character(repo, world_id=world.id, owner_id=user_id, name="Bob")

    camp_res = client.post(
        "/api/campaigns",
        json={
            "name": "CC05 First Person",
            "world_id": world.id,
            "character_id": alice.id,
            "character_ids": [alice.id, bob.id],
            "start_focus": "character",
            "narrative_voice": "first_person",
        },
    )
    assert camp_res.status_code == 200
    camp_id = camp_res.json()["campaign"]["id"]

    # Seed distinct private shards for Alice vs Bob
    alice_shard = MemoryShard(
        id="shard_alice_vault",
        title="Alice's Secret Vault Key",
        content="Alice hid the brass vault key inside her boot heel.",
        keywords=["vault", "key", "boot"],
        emotional_weight=0.9,
    )
    bob_shard = MemoryShard(
        id="shard_bob_poison",
        title="Bob's Poison Vial",
        content="Bob keeps a hidden cyanide ampoule in his sleeve.",
        keywords=["vault", "key", "cyanide"],
        emotional_weight=0.9,
    )
    repo.update_campaign_character_memories(camp_id, alice.id, [alice_shard])
    repo.update_campaign_character_memories(camp_id, bob.id, [bob_shard])

    import app.routers.campaign_routes.turn_streaming as ts_mod

    captured_recalled_ids: list[list[str]] = []
    orig_assemble = ts_mod.assemble_four_zone_messages

    def _spy_assemble(*args, **kwargs):
        captured_recalled_ids.append([m.id for m in (kwargs.get("recalled_items") or [])])
        return orig_assemble(*args, **kwargs)

    async def _fake_phase1(*args, **kwargs):
        return PreTurnAnalysis(
            user_sentiment="curious",
            subtext_interpretation="asking about the vault key",
            mentioned_entities=["vault", "key"],
            memory_search_queries=["vault key"],
            active_speaker_id=bob.id,
            speaker_order=[bob.id, alice.id],
        )

    monkeypatch.setattr(ts_mod, "assemble_four_zone_messages", _spy_assemble)
    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", _fake_phase1)

    with client.stream(
        "POST",
        f"/api/campaigns/{camp_id}/turns/stream",
        json={"user_message": "Bob, what do you know about the vault key?"},
    ) as resp:
        assert resp.status_code == 200
        _ = resp.read()

    assert captured_recalled_ids
    recalled = captured_recalled_ids[-1]
    assert any(rid.endswith("shard_alice_vault") for rid in recalled)
    assert all(not rid.endswith("shard_bob_poison") for rid in recalled)


def test_cc11_gossip_requires_attributed_quoted_dialogue_and_age_context(
    empty_repo: CantinaRepository,
) -> None:
    """CC-11: Unquoted narration, non-holder quotes, and bare numbers never unlock gossip secrets."""
    user = seed_user(empty_repo, user_id="u_cc11")
    world = seed_world(empty_repo, owner_id=user.id)
    alice = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Alice Vance")
    bob = seed_character(empty_repo, world_id=world.id, owner_id=user.id, name="Bob Mercer")

    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Deckard",
            age="34",
            age_is_secret=True,
            equipped=[
                PersonaItemInstance(
                    id="item_deck",
                    name="Militech Cyberdeck",
                    is_secret=True,
                    trigger_keywords=["militech deck"],
                )
            ],
            lore_entries=[
                PersonaLoreEntry(
                    id="lore_syndicate",
                    title="Crimson Syndicate",
                    content="Former courier for the Crimson Syndicate.",
                    is_secret=True,
                    trigger_keywords=["crimson syndicate"],
                )
            ],
        ),
        owner_id=user.id,
    )

    st_alice = CharacterStateSnapshot(
        turn_id="t1",
        character_id=alice.id,
        current_location_id=world.locations[0].id,
        mood_label="Alert",
        active_want="Watch",
        active_plan="Watch",
        unlocked_persona_keys=["age", "item_deck", "lore_syndicate"],
    )
    st_bob = CharacterStateSnapshot(
        turn_id="t1",
        character_id=bob.id,
        current_location_id=world.locations[0].id,
        mood_label="Calm",
        active_want="Listen",
        active_plan="Listen",
        unlocked_persona_keys=[],
    )
    states = {alice.id: st_alice, bob.id: st_bob}

    # 1. Narrator prose / internal monologue outside quotes must NOT unlock
    unquoted = verify_prose_gossip_exchanges(
        raw_prose="Alice remembered the militech deck and the crimson syndicate from 34 days ago.",
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=alice.id,
    )
    assert unquoted == []

    # 2. Quote explicitly attributed to Bob (who does NOT know secret) must NOT credit Alice
    bob_speaking = verify_prose_gossip_exchanges(
        raw_prose='Alice stood silently by the door. "The militech deck looks familiar," Bob muttered.',
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=alice.id,
    )
    assert bob_speaking == []

    # 3. Bare numeric age inside Alice's quote ('34 credits') must NOT unlock secret age
    bare_num = verify_prose_gossip_exchanges(
        raw_prose='Alice tossed coins down. "That drink costs 34 credits," she said.',
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=alice.id,
    )
    assert bare_num == []

    # 4. Contextual age inside Alice's quote MUST unlock secret age for Bob
    ctx_age = verify_prose_gossip_exchanges(
        raw_prose='Alice leaned in toward Bob. "Deckard turned 34 last winter," she whispered.',
        present_characters=[alice, bob],
        all_character_states=states,
        persona_snapshot=persona,
        speaker_id=alice.id,
    )
    assert len(ctx_age) == 1
    assert ctx_age[0].source_character_id == alice.id
    assert ctx_age[0].recipient_character_id == bob.id
    assert ctx_age[0].trait_key == "age"
