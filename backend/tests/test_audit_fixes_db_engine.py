"""Regression tests for confirmed backend DB, vector store, schema, engine, and wizard audit fixes."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from app.config import settings
from app.db.repos.pov_switch_helpers import _reconcile_parties_and_member_plans
from app.db.repository import CantinaRepository
from app.db.vector_math import (
    _normalize_vector,
    compute_local_hash_embedding,
    current_embedding_fingerprint,
)
from app.engine.chapter_novelizer import stream_chapter_novelization
from app.engine.clerk.memories import CompactedMemorySpec, compact_character_memories
from app.engine.phase4_prose import stream_phase4_prose
from app.schemas.character import (
    BaselinePsyche,
    CharacterStateSnapshot,
    CharacterUpdatePayload,
    CharacterWizardLLMOutput,
    CharacterWizardSeed,
    CognitionBlock,
    MemoryShard,
    sanitize_character_markup,
)
from app.schemas.party import PartyRecord
from app.schemas.turn import PreTurnAnalysis, TurnNodeRecord
from app.wizards.char_gen.draft_pipeline import generate_character_draft
from app.wizards.character_extractor import (
    DistinctiveFeaturesExtractionLLMOutput,
    PersonaTraitsExtractionLLMOutput,
    QuirksFlawsExtractionLLMOutput,
    RewrittenBioLLMOutput,
    RewrittenDemeanorLLMOutput,
    RewrittenPersonaLLMOutput,
    extract_features_from_bio,
    extract_persona_traits_from_demeanor,
    extract_quirks_from_demeanor,
)
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _make_repo(tmp_path: Path) -> CantinaRepository:
    repo = CantinaRepository(str(tmp_path / "audit_fixes.db"))
    repo.init_db()
    return repo


def _make_state(location_id: str, character_id: str, turn_id: str = "turn_0") -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=character_id,
        current_location_id=location_id,
        mood_label="focused",
        valence=0.1,
        arousal=0.3,
        active_want="Verify state",
        active_plan="- Inspect logs",
    )


def _append_turn(
    repo: CantinaRepository,
    *,
    turn_id: str,
    campaign_id: str,
    parent: TurnNodeRecord,
    actor_id: str,
    raw_prose: str,
    user_message: str = "Continue.",
) -> TurnNodeRecord:
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent.id,
        depth_index=parent.depth_index + 1,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="beat",
            spatial_intent="stay",
        ),
        world_snapshot=parent.world_snapshot.model_copy(update={"turn_id": turn_id}),
        character_state=parent.character_state.model_copy(update={"turn_id": turn_id}) if parent.character_state else None,
        recalled_items=[],
    )


def _char_to_update_payload(char: Any, **overrides: Any) -> CharacterUpdatePayload:
    data = char.model_dump()
    allowed = set(CharacterUpdatePayload.model_fields.keys())
    filtered = {k: v for k, v in data.items() if k in allowed}
    filtered.update(overrides)
    return CharacterUpdatePayload.model_validate(filtered)


# ---------------------------------------------------------------------------
# #12.1 & #12.9: restore_character_version blobs, world_id, dims=0, NaN/Inf
# ---------------------------------------------------------------------------


def test_restore_character_version_indexes_valid_embeddings_and_searches(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(
        repo,
        owner_id=user.id,
        world_id=world.id,
        memory_shards=[
            MemoryShard(
                id="shard_v1_0",
                title="Cobalt Cipher",
                content="She hid the cobalt cipher key beneath the wet pier.",
                keywords=["cobalt", "cipher", "pier"],
                emotional_weight=0.9,
            )
        ],
    )
    # Create v2 with a different shard, then restore back to v1
    updated = repo.update_character(
        char.id,
        _char_to_update_payload(
            char,
            memory_shards=[
                MemoryShard(
                    id="shard_v2_0",
                    title="Red Herring",
                    content="A completely unrelated tavern rumor about brass coins.",
                    keywords=["tavern", "brass"],
                    emotional_weight=0.4,
                )
            ],
        ),
        owner_id=user.id,
    )
    assert updated.version == 2

    # Inject a campaign-scoped shard that must NOT be deleted by base update/restore
    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, character_id, campaign_id,
                title, content, keywords_json, embedding_blob, embedding_fingerprint
            ) VALUES (?, 'character_shard', ?, ?, 'camp_keep', 'Private Camp', 'Private memory', '[]', ?, ?)
            """,
            (
                f"shard_camp_keep_{char.id}_0",
                world.id,
                char.id,
                compute_local_hash_embedding("private").astype(np.float32).tobytes(),
                current_embedding_fingerprint(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    restored = repo.restore_character_version(char.id, 1, owner_id=user.id)
    conn = repo._connect()
    try:
        base_rows = conn.execute(
            "SELECT id, world_id, length(embedding_blob) AS blob_len, embedding_fingerprint "
            "FROM vector_entries WHERE character_id = ? AND source_type = 'character_shard' AND campaign_id IS NULL",
            (restored.id,),
        ).fetchall()
        camp_rows = conn.execute(
            "SELECT id FROM vector_entries WHERE campaign_id = 'camp_keep' AND character_id = ?",
            (char.id,),
        ).fetchall()
    finally:
        conn.close()

    assert len(base_rows) == 1
    assert base_rows[0]["blob_len"] > 0
    assert base_rows[0]["embedding_fingerprint"] == current_embedding_fingerprint()
    assert base_rows[0]["world_id"] == world.id
    assert len(camp_rows) == 1

    recalled = asyncio.run(
        repo.vector_store.search_memories(
            queries=["cobalt cipher beneath the pier"],
            mentioned_entities=["cobalt"],
            world_id=world.id,
            character_id=restored.id,
            campaign_id="camp_missing",
            valid_branch_turn_ids=set(),
            top_k=3,
        )
    )
    assert any(item.title == "Cobalt Cipher" for item in recalled)


def test_arestore_character_version_computes_non_empty_embeddings(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(
        repo,
        owner_id=user.id,
        world_id=world.id,
        memory_shards=[
            MemoryShard(
                id="s0",
                title="Silver Lantern",
                content="The silver lantern hung over the locked cellar stair.",
                keywords=["lantern", "cellar"],
            )
        ],
    )
    repo.update_character(
        char.id,
        _char_to_update_payload(char, memory_shards=[]),
        owner_id=user.id,
    )
    restored = asyncio.run(repo.arestore_character_version(char.id, 1, owner_id=user.id))
    conn = repo._connect()
    try:
        row = conn.execute(
            "SELECT length(embedding_blob) AS blob_len, embedding_fingerprint FROM vector_entries "
            "WHERE character_id = ? AND source_type = 'character_shard' AND campaign_id IS NULL",
            (restored.id,),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row["blob_len"] > 0
    assert row["embedding_fingerprint"] == current_embedding_fingerprint()


def test_vector_math_guards_dims_zero_and_non_finite() -> None:
    empty_vec = compute_local_hash_embedding("abc", dims=0)
    assert empty_vec.shape == (0,)
    assert empty_vec.dtype == np.float32

    with pytest.raises(ValueError):
        _normalize_vector([1.0, float("nan"), 0.0])
    with pytest.raises(ValueError):
        _normalize_vector([float("inf"), 0.0, 0.0])


def test_rank_candidate_rows_skips_empty_blob(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    world = seed_world(repo, owner_id=seed_user(repo).id)
    conn = repo.vector_store._connect()
    try:
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, character_id, title, content, keywords_json,
                embedding_blob, embedding_fingerprint
            ) VALUES ('corrupt_empty', 'lore', ?, NULL, 'Corrupt', 'Empty blob row', '[]', ?, ?)
            """,
            (world.id, b"", current_embedding_fingerprint()),
        )
        conn.commit()
    finally:
        conn.close()

    recalled = asyncio.run(
        repo.vector_store.search_memories(
            queries=["corrupt empty blob"],
            mentioned_entities=[],
            world_id=world.id,
            character_id="char_none",
            campaign_id="camp_none",
            valid_branch_turn_ids=set(),
        )
    )
    assert recalled == []


# ---------------------------------------------------------------------------
# #12.2: Linear-time ReDoS-safe markup sanitization
# ---------------------------------------------------------------------------


def test_sanitize_character_markup_semantics_and_linear_time() -> None:
    assert sanitize_character_markup("Age < 30 and x > 5") == "Age < 30 and x > 5"
    assert (
        sanitize_character_markup(
            "<THINK data-x='1'>secret chain</think> Hello <i>quiet <em>world</em></i>!",
            preserve_italics=True,
        )
        == "Hello *quiet world*!"
    )
    assert (
        sanitize_character_markup("<i>First\n\nSecond</i>", preserve_italics=True)
        == "*First*\n\n*Second*"
    )
    assert sanitize_character_markup("<think>unclosed Age < 30") == "unclosed Age < 30"

    t0 = time.perf_counter()
    sanitize_character_markup("<think>" * 5000)
    sanitize_character_markup("<i>" * 5000, preserve_italics=True)
    sanitize_character_markup("<i>" * 2500 + "</i>" * 2500, preserve_italics=True)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5, f"Expected linear-time sanitization, took {elapsed:.3f}s"


# ---------------------------------------------------------------------------
# #12.3 & #12.4: Scoped recall isolation & VectorStore SQLite PRAGMAs
# ---------------------------------------------------------------------------


def test_vector_store_connect_sets_pragmas(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    conn = repo.vector_store._connect()
    try:
        busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
    finally:
        conn.close()
    assert int(busy_timeout) == 5000
    assert int(foreign_keys) == 1


def test_search_memories_for_characters_isolates_scoring_scopes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char_a = seed_character(repo, owner_id=user.id, world_id=world.id, name="Alice")
    char_b = seed_character(repo, owner_id=user.id, world_id=world.id, name="Bob")
    camp = seed_campaign(
        repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=char_a.id,
    )
    vs = repo.vector_store

    # Character A has 12 high-similarity private shards matching the query
    for i in range(12):
        vs.upsert_entry(
            entry_id=f"shard_a_{i}",
            source_type="character_shard",
            world_id=world.id,
            character_id=char_a.id,
            title=f"Harbor Signal {i}",
            content=f"Harbor signal cipher protocol variant {i} at the dock.",
            keywords=["harbor", "signal", "cipher"],
        )
    # Character B has 1 relevant private shard
    vs.upsert_entry(
        entry_id="shard_b_only",
        source_type="character_shard",
        world_id=world.id,
        character_id=char_b.id,
        title="Bob Harbor Note",
        content="Bob keeps a harbor signal log inside the dry locker.",
        keywords=["harbor", "signal"],
    )
    # Excluded working-window turn that would occupy top rank if scored before filtering
    vs.upsert_entry(
        entry_id="tv_turn_excluded",
        source_type="turn_verbatim",
        world_id=world.id,
        campaign_id=camp.id,
        anchor_turn_id="turn_excluded",
        title="Recent Harbor Signal",
        content="Harbor signal cipher protocol dock recent working window turn.",
        keywords=["harbor", "signal", "cipher"],
    )

    bundle = asyncio.run(
        vs.search_memories_for_characters(
            queries=["harbor signal cipher"],
            mentioned_entities=["harbor"],
            world_id=world.id,
            campaign_id=camp.id,
            character_ids=[char_a.id, char_b.id],
            valid_branch_turn_ids={"turn_excluded"},
            present_turn_ids_by_char={char_a.id: {"turn_excluded"}, char_b.id: {"turn_excluded"}},
            exclude_turn_ids={"turn_excluded"},
            top_k=2,
        )
    )
    b_ids = [item.id for item in bundle.by_character[char_b.id]]
    assert "shard_b_only" in b_ids
    assert not any(mid.startswith("shard_a_") for mid in b_ids)
    assert "tv_turn_excluded" not in [item.id for item in bundle.shared_scene_items]


# ---------------------------------------------------------------------------
# #12.5: BEGIN IMMEDIATE atomicity in delete_last_turn & checkout_turn_branch
# ---------------------------------------------------------------------------


def test_delete_last_turn_refuses_when_child_appears_before_commit(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc_id = world.locations[0].id
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp = seed_campaign(
        repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=char.id,
    )
    root = repo.get_turn_node(str(camp.active_leaf_turn_id))
    turn1 = _append_turn(
        repo,
        turn_id="t_del_1",
        campaign_id=camp.id,
        parent=root,
        actor_id=char.id,
        raw_prose="She scans the room.",
        user_message="Look around",
    )

    orig_get_campaign = repo.get_campaign

    def _interleave_child_insert(*args: Any, **kwargs: Any) -> Any:
        result = orig_get_campaign(*args, **kwargs)
        # Simulate a concurrent writer inserting a child turn right before delete_last_turn enters BEGIN IMMEDIATE
        _append_turn(
            repo,
            turn_id="t_del_child",
            campaign_id=camp.id,
            parent=turn1,
            actor_id=char.id,
            raw_prose="She steps forward.",
            user_message="Step forward",
        )
        return result

    with (
        patch.object(repo, "get_campaign", side_effect=_interleave_child_insert),
        pytest.raises(ValueError, match=r"not the active last message turn|descendant"),
    ):
        repo.delete_last_turn(camp.id, turn_id=turn1.id, owner_id=user.id)


def test_checkout_turn_branch_validates_inside_tx_and_rejects_foreign_turn(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc_id = world.locations[0].id
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp1 = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    camp2 = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    turn2 = repo.get_turn_node(str(camp2.active_leaf_turn_id))
    with pytest.raises(ValueError, match="does not belong"):
        repo.checkout_turn_branch(camp1.id, turn2.id, owner_id=user.id)
    with pytest.raises(KeyError):
        repo.checkout_turn_branch(camp1.id, "nonexistent_turn", owner_id=user.id)


# ---------------------------------------------------------------------------
# #12.6: required_properties passed on complete_structured calls
# ---------------------------------------------------------------------------


def test_complete_structured_calls_pass_required_properties(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)

    captured: list[tuple[str, list[str] | None]] = []

    async def _fake_complete_structured(
        messages: Any, schema_cls: type[Any], **kwargs: Any
    ) -> Any:
        captured.append((schema_cls.__name__, kwargs.get("required_properties")))
        if schema_cls is DistinctiveFeaturesExtractionLLMOutput:
            return schema_cls(distinctive_features=["amber eyes"])
        if schema_cls is RewrittenBioLLMOutput:
            return schema_cls(cleaned_bio="Cleaned bio.")
        if schema_cls is PersonaTraitsExtractionLLMOutput:
            return schema_cls(moral_code=["never lies"], quirks_flaws=["taps fingers"])
        if schema_cls is RewrittenPersonaLLMOutput:
            return schema_cls(cleaned_core_persona="Cleaned persona.")
        if schema_cls is QuirksFlawsExtractionLLMOutput:
            return schema_cls(quirks_flaws=["taps fingers"])
        if schema_cls is RewrittenDemeanorLLMOutput:
            return schema_cls(cleaned_core_persona="Cleaned demeanor.")
        if schema_cls is CompactedMemorySpec:
            return schema_cls(title="Consolidated", content="One sentence. Two sentences.")
        if schema_cls is CharacterWizardLLMOutput:
            return CharacterWizardLLMOutput(
                name="Test",
                tagline="Tag",
                character_bio="Bio",
                physical_appearance="",
                core_persona="Persona",
                initial_message="Hello.",
                baseline_psyche=BaselinePsyche(
                    mood_label="calm",
                    valence=0.0,
                    arousal=0.2,
                    core_drive="Explore the sector",
                    core_fear="Being trapped",
                    default_want="Explore",
                    default_plan="- Wait",
                ),
            )
        raise AssertionError(f"Unexpected schema {schema_cls}")

    with (
        patch("app.wizards.character_extractor.llm_client.complete_structured", side_effect=_fake_complete_structured),
        patch("app.engine.clerk.memories.llm_client.complete_structured", side_effect=_fake_complete_structured),
        patch("app.wizards.char_gen.draft_pipeline.llm_client.complete_structured", side_effect=_fake_complete_structured),
    ):
        asyncio.run(extract_features_from_bio("She has amber eyes and works nights."))
        asyncio.run(extract_persona_traits_from_demeanor("She never lies and taps fingers."))
        asyncio.run(extract_quirks_from_demeanor("She taps fingers when nervous."))
        asyncio.run(
            compact_character_memories(
                [
                    MemoryShard(id="m1", title="A", content="First memory.", keywords=["a"]),
                    MemoryShard(id="m2", title="B", content="Second memory.", keywords=["b"]),
                ],
                char,
            )
        )
        asyncio.run(
            generate_character_draft(
                CharacterWizardSeed(
                    name="Test",
                    archetype="Courier",
                    role_in_story="Lead",
                    personality_keywords=["calm"],
                ),
                world=world,
                prompt_template="Custom legacy single pass prompt.",
            )
        )

    expected_models = {
        "DistinctiveFeaturesExtractionLLMOutput": list(DistinctiveFeaturesExtractionLLMOutput.model_fields.keys()),
        "RewrittenBioLLMOutput": list(RewrittenBioLLMOutput.model_fields.keys()),
        "PersonaTraitsExtractionLLMOutput": list(PersonaTraitsExtractionLLMOutput.model_fields.keys()),
        "RewrittenPersonaLLMOutput": list(RewrittenPersonaLLMOutput.model_fields.keys()),
        "QuirksFlawsExtractionLLMOutput": list(QuirksFlawsExtractionLLMOutput.model_fields.keys()),
        "RewrittenDemeanorLLMOutput": list(RewrittenDemeanorLLMOutput.model_fields.keys()),
        "CompactedMemorySpec": list(CompactedMemorySpec.model_fields.keys()),
        "CharacterWizardLLMOutput": list(CharacterWizardLLMOutput.model_fields.keys()),
    }
    captured_map = dict(captured)
    for name, keys in expected_models.items():
        assert captured_map.get(name) == keys, f"Missing/mismatched required_properties for {name}"


# ---------------------------------------------------------------------------
# #12.7: contextlib.aclosing closes delegated async streams synchronously
# ---------------------------------------------------------------------------


def test_stream_phase4_prose_closes_upstream_stream_synchronously(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc = world.locations[0]
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    state = _make_state(loc.id, char.id)

    closed = False

    async def _inner_stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        nonlocal closed
        try:
            yield "First chunk. "
            yield "Second chunk. "
        finally:
            closed = True

    class _FakeClient:
        stream_chat = staticmethod(_inner_stream)

    async def _run() -> None:
        gen = stream_phase4_prose(
            messages=[{"role": "user", "content": "hi"}],
            user_message="hi",
            character=char,
            previous_state=state,
            active_location=loc,
            neighbors=[],
            recalled_items=[],
            pre_turn=None,  # type: ignore[arg-type]
        )
        await gen.__anext__()
        await gen.__anext__()
        await gen.aclose()

    fake_client = _FakeClient()
    with (
        patch("app.engine.phase4_prose.llm_client", fake_client),
        patch("app.engine.phase3_actor.llm_client", fake_client),
    ):
        asyncio.run(_run())
    assert closed is True


def test_stream_chapter_novelization_closes_upstream_stream_synchronously(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc = world.locations[0]
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)

    closed = False

    async def _inner_stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        nonlocal closed
        try:
            yield "Chapter prose chunk one. "
            yield "Chapter prose chunk two. "
        finally:
            closed = True

    class _FakeClient:
        stream_chat = staticmethod(_inner_stream)

    async def _run() -> None:
        gen = stream_chapter_novelization(
            bundle.active_branch_turns,
            bundle,
            world_name=world.name,
            chapter_number=1,
            chapter_profile=settings.actor_profile,
            clerk_profile=settings.clerk_profile,
            chapter_max_tokens=1024,
            resolved_prompts={},
            llm=_FakeClient(),  # type: ignore[arg-type]
        )
        async for ev in gen:
            if ev["event"] == "delta":
                break
        await gen.aclose()

    asyncio.run(_run())
    assert closed is True


# ---------------------------------------------------------------------------
# #12.8: EXPLAIN QUERY PLAN, batch bundle loading, O(N) leaf counts
# ---------------------------------------------------------------------------


def test_query_plans_and_bundle_avoids_n_plus_one(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    conn = repo._connect()
    try:
        edge_plan = " ".join(
            str(r["detail"])
            for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM location_edges WHERE world_id = ?", ("w1",)).fetchall()
        )
        vec_plan = " ".join(
            str(r["detail"])
            for r in conn.execute(
                "EXPLAIN QUERY PLAN DELETE FROM vector_entries WHERE world_id = ? AND location_id IN ('l1')",
                ("w1",),
            ).fetchall()
        )
    finally:
        conn.close()
    assert "idx_location_edges_world" in edge_plan
    assert "idx_vector_entries_location" in vec_plan

    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc_id = world.locations[0].id
    chars = [seed_character(repo, owner_id=user.id, world_id=world.id, name=f"Char{i}") for i in range(5)]
    camp = seed_campaign(
        repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=chars[0].id,
        character_ids=[c.id for c in chars],
    )

    with (
        patch.object(repo, "get_character", wraps=repo.get_character) as spy_get_char,
        patch.object(repo, "get_location", wraps=repo.get_location) as spy_get_loc,
    ):
        bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)

    assert all(c.id in bundle.character_records for c in chars)
    assert spy_get_char.call_count == 0
    assert spy_get_loc.call_count == 0


def test_prose_replace_candidates_bottom_up_leaf_counts(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    root = repo.get_turn_node(str(camp.active_leaf_turn_id))
    t1 = _append_turn(repo, turn_id="pr_t1", campaign_id=camp.id, parent=root, actor_id=char.id, raw_prose="Branch A.", user_message="a")
    _append_turn(repo, turn_id="pr_t2", campaign_id=camp.id, parent=root, actor_id=char.id, raw_prose="Branch B.", user_message="b")
    _append_turn(repo, turn_id="pr_t3", campaign_id=camp.id, parent=t1, actor_id=char.id, raw_prose="Branch A1.", user_message="c")
    result = repo.get_prose_replace_candidates(
        camp.id, scope="branch", leaf_turn_id=t1.id, working_memory_turns=5, owner_id=user.id
    )
    by_id = {c["turn_id"]: c for c in result["candidates"]}
    assert "2 branches" in (by_id[root.id]["shared_branch_warning"] or "")
    assert by_id[t1.id]["shared_branch_warning"] is None


# ---------------------------------------------------------------------------
# #12.9: Empty party member_ids & chunked admin media purge
# ---------------------------------------------------------------------------


def test_reconcile_parties_handles_empty_member_ids() -> None:
    empty_party = PartyRecord.model_construct(
        id="p_empty",
        name="Empty",
        location_id="loc_1",
        leader_id="missing",
        member_ids=[],
        movement_plan=None,
    )
    updated_parties, _ = _reconcile_parties_and_member_plans(
        parties=[empty_party],
        target_actor_id="char_target",
        persona_character_id=None,
        char_states={},
    )
    assert len(updated_parties) == 1
    assert updated_parties[0].leader_id == "missing"


def test_execute_admin_media_purge_chunks_large_id_lists(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    conn = repo._connect()
    try:
        rows = [
            (f"m_{i}", user.id, "character", "image", "album", f"m_{i}.png", "image/png", 10, 0, "2026-01-01T00:00:00Z")
            for i in range(505)
        ]
        conn.executemany(
            "INSERT INTO media_assets (id, owner_id, entity_scope, media_type, role, filename, mime_type, byte_size, is_public, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()

    repo.execute_admin_media_purge(purge_images=True, purge_videos=True)
    conn = repo._connect()
    try:
        remaining = conn.execute("SELECT COUNT(*) FROM media_assets WHERE is_public = 0").fetchone()[0]
    finally:
        conn.close()
    assert remaining == 0
