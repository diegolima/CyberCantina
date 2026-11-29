"""Unit and integration tests for Phase A: Semantic Retrieval Core."""

from __future__ import annotations

import asyncio
import json
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app import config
from app.config import AppSettings, EmbeddingProfile, settings
from app.db import vector_math as vm_module
from app.db import vector_store as vs_module
from app.db.repository import CantinaRepository
from app.db.vector_math import (
    FASTEMBED_MODEL_NAME,
    current_embedding_fingerprint,
    embed_texts_with_fingerprint,
    reset_fastembed_model_cache,
)
from app.engine.clerk.memories import apply_extracted_character_memories
from app.engine.clerk.pipeline import run_phase5_post_turn_clerk
from app.engine.phase1_pre import (
    PHASE1_KNOWN_ENTITIES_LIMIT,
    run_phase1_pre_analysis,
    select_prioritized_known_entities,
)
from app.providers.seeder import (
    FASTEMBED_MIGRATION_META_KEY,
    ensure_fastembed_default_and_migrate,
)
from app.schemas.character import (
    CharacterUpdatePayload,
    CognitionBlock,
    MemoryShard,
    merge_superseded_turn_ids,
)
from app.schemas.turn import (
    ExtractedCharacterMemory,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNodeDraft
from app.services.zcc_campaign_io import (
    _remap_memory_shards_json,
    extract_campaign_export_bundle,
)
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _make_turn(
    repo: CantinaRepository,
    *,
    turn_id: str,
    campaign_id: str,
    character_id: str,
    location_id: str,
    parent_turn_id: str,
    depth_index: int,
    user_message: str,
    raw_prose: str,
) -> TurnNodeRecord:
    parent = repo.get_turn_node(parent_turn_id)
    char_state = parent.character_state.model_copy(
        update={"turn_id": turn_id, "current_location_id": location_id}
    )
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        actor_id=character_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(
            recall="Recall",
            feeling="Calm",
            valence=0.0,
            arousal=0.0,
            want="Continue",
            plan="Proceed",
        ),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=WorldStateSnapshot(
            turn_id=turn_id,
            active_location_id=location_id,
            world_timestamp=parent.world_snapshot.world_timestamp,
        ),
        character_state=char_state,
        recalled_items=[],
        post_turn=PostTurnStateDelta(),
    )


def _setup_campaign_with_two_branches(
    repo: CantinaRepository,
) -> tuple[str, str, str, str, str, str, str]:
    user = seed_user(repo)
    world = seed_world(
        repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Pier 4",
                summary="Foggy industrial quay.",
                description="Rusting cranes loom over dark water.",
                is_starting_location=True,
                is_hub=True,
            )
        ],
    )
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Vex")
    camp = seed_campaign(
        repo, owner_id=user.id, world_id=world.id, character_id=char.id
    )
    loc_id = world.locations[0].id
    root = repo.get_turn_node(camp.active_leaf_turn_id)
    t_anc = _make_turn(
        repo,
        turn_id="turn_anc",
        campaign_id=camp.id,
        character_id=char.id,
        location_id=loc_id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Let's make a deal.",
        raw_prose="We owe credits at Pier 4.",
    )
    t_branch_a = _make_turn(
        repo,
        turn_id="turn_branch_a",
        campaign_id=camp.id,
        character_id=char.id,
        location_id=loc_id,
        parent_turn_id=t_anc.id,
        depth_index=2,
        user_message="Branch A: pay half.",
        raw_prose="Paid half the Pier 4 debt.",
    )
    t_branch_b = _make_turn(
        repo,
        turn_id="turn_branch_b",
        campaign_id=camp.id,
        character_id=char.id,
        location_id=loc_id,
        parent_turn_id=t_anc.id,
        depth_index=2,
        user_message="Branch B: skip town.",
        raw_prose="Refused to pay the Pier 4 debt.",
    )
    return user.id, world.id, char.id, camp.id, t_anc.id, t_branch_a.id, t_branch_b.id


# ------------------------------------------------------------------ 5c: Branch-Safe Shard Supersession


@pytest.mark.asyncio
async def test_branch_safe_shard_supersession_and_cleanup(
    empty_repo: CantinaRepository,
) -> None:
    _uid, world_id, char_id, camp_id, t_anc_id, t_a_id, t_b_id = (
        _setup_campaign_with_two_branches(empty_repo)
    )
    char = empty_repo.get_character(char_id)
    t_anc = empty_repo.get_turn_node(t_anc_id)
    t_a = empty_repo.get_turn_node(t_a_id)
    t_b = empty_repo.get_turn_node(t_b_id)

    anc_shard = MemoryShard(
        id="mem_anc_debt",
        title="Pier 4 Debt",
        content="Owed 500 credits at Pier 4.",
        keywords=["Pier 4", "debt"],
        origin="clerk_ephemeral",
        significance="commitment",
        anchor_turn_id=t_anc.id,
        created_at_depth=t_anc.depth_index,
    )
    raw_shards = [anc_shard]

    # Branch A supersedes anc_shard
    apply_extracted_character_memories(
        extracted_memories=[
            ExtractedCharacterMemory(
                character_id=char_id,
                title="Pier 4 Debt Halved",
                content="Paid half the Pier 4 debt on Branch A.",
                keywords=["Pier 4", "debt"],
                significance="commitment",
                supersedes_memory_id="mem_anc_debt",
            )
        ],
        present_characters=[char],
        default_character=char,
        raw_shards_by_char={char_id: raw_shards},
        valid_turn_ids={t.id for t in empty_repo.get_branch_turn_chain(t_a.id)},
        completed_turn=t_a,
    )
    # Branch B also supersedes the same ancestor shard
    apply_extracted_character_memories(
        extracted_memories=[
            ExtractedCharacterMemory(
                character_id=char_id,
                title="Pier 4 Debt Defaulted",
                content="Skipped out on the Pier 4 debt on Branch B.",
                keywords=["Pier 4", "debt"],
                significance="commitment",
                supersedes_memory_id="mem_anc_debt",
            )
        ],
        present_characters=[char],
        default_character=char,
        raw_shards_by_char={char_id: raw_shards},
        valid_turn_ids={t.id for t in empty_repo.get_branch_turn_chain(t_b.id)},
        completed_turn=t_b,
    )

    assert anc_shard is not raw_shards[0]
    assert merge_superseded_turn_ids(
        raw_shards[0].superseded_at_turn_id, raw_shards[0].superseded_at_turn_ids
    ) == [t_a.id, t_b.id]

    await empty_repo.aupdate_campaign_character_memories(
        camp_id, char_id, raw_shards, preserve_other_branches=False
    )

    chain_anc = {t.id for t in empty_repo.get_branch_turn_chain(t_anc.id)}
    chain_a = {t.id for t in empty_repo.get_branch_turn_chain(t_a.id)}
    chain_b = {t.id for t in empty_repo.get_branch_turn_chain(t_b.id)}

    assert [
        s.title for s in empty_repo.get_campaign_character_memories(camp_id, char_id, chain_anc) or []
    ] == ["Pier 4 Debt"]
    assert [
        s.title for s in empty_repo.get_campaign_character_memories(camp_id, char_id, chain_a) or []
    ] == ["Pier 4 Debt Halved"]
    assert [
        s.title for s in empty_repo.get_campaign_character_memories(camp_id, char_id, chain_b) or []
    ] == ["Pier 4 Debt Defaulted"]

    # VectorStore search must isolate both sibling supersessions cleanly
    hits_a = await empty_repo.vector_store.search_memories(
        queries=["Pier 4 debt"],
        mentioned_entities=["Pier 4"],
        world_id=world_id,
        character_id=char_id,
        campaign_id=camp_id,
        valid_branch_turn_ids=chain_a,
        top_k=5,
    )
    assert [h.title for h in hits_a] == ["Pier 4 Debt Halved"]

    hits_b = await empty_repo.vector_store.search_memories(
        queries=["Pier 4 debt"],
        mentioned_entities=["Pier 4"],
        world_id=world_id,
        character_id=char_id,
        campaign_id=camp_id,
        valid_branch_turn_ids=chain_b,
        top_k=5,
    )
    assert [h.title for h in hits_b] == ["Pier 4 Debt Defaulted"]

    # Deleting Branch B prunes t_b.id from both campaign_character_memories and vector_entries
    empty_repo.checkout_turn_branch(camp_id, t_b.id)
    empty_repo.delete_last_turn(camp_id, t_b.id)
    reloaded = empty_repo.get_raw_campaign_character_memories(camp_id, char_id)
    anc_after = next(s for s in reloaded if s.id == "mem_anc_debt")
    assert anc_after.superseded_at_turn_ids == [t_a.id]
    assert all(s.title != "Pier 4 Debt Defaulted" for s in reloaded)


def test_zcc_campaign_export_and_remap_preserve_superseded_turn_ids(
    empty_repo: CantinaRepository,
) -> None:
    uid, _wid, char_id, camp_id, t_anc_id, t_a_id, t_b_id = (
        _setup_campaign_with_two_branches(empty_repo)
    )
    shards = [
        MemoryShard(
            id="mem_1",
            title="Old Pact",
            content="Swore a pact.",
            keywords=["pact"],
            anchor_turn_id=t_anc_id,
            superseded_at_turn_ids=[t_a_id, t_b_id],
        )
    ]
    empty_repo.update_campaign_character_memories(
        camp_id, char_id, shards, preserve_other_branches=False
    )
    empty_repo.checkout_turn_branch(camp_id, t_a_id)

    extracted = extract_campaign_export_bundle(
        empty_repo, camp_id, owner_id=uid, timeline_scope="active"
    )
    exported_shards = json.loads(
        extracted.campaign_payload["campaign_character_memories"][0]["memory_shards_json"]
    )
    # Active-branch export keeps only t_a_id and strips sibling t_b_id
    assert exported_shards[0]["superseded_at_turn_ids"] == [t_a_id]
    exported_vec = extracted.campaign_payload["vector_entries"][0]
    assert json.loads(exported_vec["superseded_at_turn_ids_json"]) == [t_a_id]

    remapped_json = _remap_memory_shards_json(
        json.dumps(exported_shards),
        {t_anc_id: "new_anc", t_a_id: "new_a"},
    )
    remapped = json.loads(remapped_json)
    assert remapped[0]["anchor_turn_id"] == "new_anc"
    assert remapped[0]["superseded_at_turn_ids"] == ["new_a"]


# ------------------------------------------------------------------ 5a: Incremental Shard Embeddings


@pytest.mark.asyncio
async def test_incremental_shard_embeddings_and_legacy_id_cleanup(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _uid, world_id, char_id, camp_id, t_anc_id, _t_a_id, _t_b_id = (
        _setup_campaign_with_two_branches(empty_repo)
    )
    embed_calls: list[str] = []

    async def spy_embed(text: str) -> np.ndarray:
        embed_calls.append(text)
        return vm_module.compute_local_hash_embedding(text, dims=384)

    monkeypatch.setattr(vs_module, "embed_text", spy_embed)
    monkeypatch.setattr("app.db.repository.embed_text", spy_embed)

    s1 = MemoryShard(id="s_one", title="First", content="Docked at Pier 4.", keywords=["pier"])
    s2 = MemoryShard(id="s_two", title="Second", content="Met Kira at dawn.", keywords=["kira"])
    await empty_repo.aupdate_campaign_character_memories(
        camp_id, char_id, [s1, s2], preserve_other_branches=False
    )
    assert len(embed_calls) == 2

    # Verify canonical IDs use shard.id
    conn = empty_repo._connect()
    try:
        rows = conn.execute(
            "SELECT id FROM vector_entries WHERE campaign_id = ? AND source_type = 'character_shard' ORDER BY id",
            (camp_id,),
        ).fetchall()
        assert {r["id"] for r in rows} == {
            f"shard_{camp_id}_{char_id}_s_one",
            f"shard_{camp_id}_{char_id}_s_two",
        }
        # Inject a legacy positional row to verify cleanup on next write
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, character_id, campaign_id,
                title, content, keywords_json, embedding_blob, embedding_fingerprint
            )
            VALUES (?, 'character_shard', ?, ?, ?, 'Legacy', 'Old', '[]', ?, ?)
            """,
            (
                f"shard_{camp_id}_{char_id}_0",
                world_id,
                char_id,
                camp_id,
                np.ones(384, dtype=np.float32).tobytes(),
                current_embedding_fingerprint(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    embed_calls.clear()
    s1_superseded = s1.model_copy(update={"superseded_at_turn_ids": [t_anc_id]})
    s3 = MemoryShard(id="s_three", title="Third", content="Found brass key.", keywords=["key"])
    await empty_repo.aupdate_campaign_character_memories(
        camp_id, char_id, [s1_superseded, s2, s3], preserve_other_branches=False
    )
    # Only the 1 brand-new shard should be embedded (s1 metadata-only update + s2 unchanged skipped)
    assert len(embed_calls) == 1
    assert "Third" in embed_calls[0]

    conn = empty_repo._connect()
    try:
        ids = {
            r["id"]
            for r in conn.execute(
                "SELECT id FROM vector_entries WHERE campaign_id = ? AND source_type = 'character_shard'",
                (camp_id,),
            ).fetchall()
        }
        assert ids == {
            f"shard_{camp_id}_{char_id}_s_one",
            f"shard_{camp_id}_{char_id}_s_two",
            f"shard_{camp_id}_{char_id}_s_three",
        }
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_update_character_ignores_stale_fingerprint_shard_blobs(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = seed_user(empty_repo)
    world = seed_world(repo=empty_repo, owner_id=user.id)
    shard = MemoryShard(id="sh_a", title="Vow", content="Never betray the crew.", keywords=["vow"])
    char = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        memory_shards=[shard],
    )
    # Corrupt stored row fingerprint to a different embedding space
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE vector_entries SET embedding_fingerprint = 'other_space|768' WHERE character_id = ?",
            (char.id,),
        )
        conn.commit()
    finally:
        conn.close()

    payload = CharacterUpdatePayload(
        world_id=char.world_id,
        name=char.name,
        tagline=char.tagline,
        species=char.species,
        sex=char.sex,
        pronouns=char.pronouns,
        age=char.age,
        character_bio=char.character_bio,
        physical_appearance=char.physical_appearance,
        build_and_height=char.build_and_height,
        distinctive_features=char.distinctive_features,
        posture=char.posture,
        mannerisms=char.mannerisms,
        modifications=char.modifications,
        visual_aesthetic=char.visual_aesthetic,
        personality_traits=char.personality_traits,
        core_persona=char.core_persona,
        moral_code=char.moral_code,
        quirks_flaws=char.quirks_flaws,
        communication_style=char.communication_style,
        initial_message=char.initial_message,
        equipped=char.equipped,
        inventory=char.inventory,
        voice_anchors=char.voice_anchors,
        baseline_psyche=char.baseline_psyche,
        memory_shards=[shard],
        tags=char.tags,
    )
    await empty_repo.aupdate_character(char.id, payload, owner_id=user.id)

    conn = empty_repo._connect()
    try:
        row = conn.execute(
            "SELECT embedding_fingerprint FROM vector_entries WHERE character_id = ? AND source_type = 'character_shard'",
            (char.id,),
        ).fetchone()
        assert row["embedding_fingerprint"] == current_embedding_fingerprint()
    finally:
        conn.close()


# ------------------------------------------------------------------ #1: FastEmbed, Asymmetric Batching & Safe Fallback


@pytest.mark.asyncio
async def test_fastembed_asymmetric_query_passage_and_honest_fallback_fingerprint(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, list[str]]] = []

    class FakeTextEmbedding:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def query_embed(self, texts: list[str], **_kwargs: Any) -> list[np.ndarray]:
            calls.append(("query", list(texts)))
            return [np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32) for _ in texts]

        def passage_embed(self, texts: list[str], **_kwargs: Any) -> list[np.ndarray]:
            calls.append(("passage", list(texts)))
            return [np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32) for _ in texts]

    fake_mod = types.ModuleType("fastembed")
    fake_mod.TextEmbedding = FakeTextEmbedding  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastembed", fake_mod)
    monkeypatch.setattr(settings.embedding_profile, "mode", "fastembed")
    reset_fastembed_model_cache()

    assert current_embedding_fingerprint() == f"fastembed|{FASTEMBED_MODEL_NAME}"

    q_vecs, q_fp = await embed_texts_with_fingerprint(["debt at docks"], is_query=True)
    p_vecs, p_fp = await embed_texts_with_fingerprint(["owed credits at Pier 4"], is_query=False)
    assert q_fp == f"fastembed|{FASTEMBED_MODEL_NAME}"
    assert p_fp == f"fastembed|{FASTEMBED_MODEL_NAME}"
    assert q_vecs[0].shape == (4,)
    assert p_vecs[0].shape == (4,)
    assert calls == [
        ("query", ["debt at docks"]),
        ("passage", ["owed credits at Pier 4"]),
    ]

    # If fastembed raises at runtime, fallback must stamp local_hash|384 (never fastembed|...)
    class BrokenTextEmbedding:
        def __init__(self, **_kwargs: Any) -> None:
            raise RuntimeError("offline cache missing")

    broken_mod = types.ModuleType("fastembed")
    broken_mod.TextEmbedding = BrokenTextEmbedding  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastembed", broken_mod)
    reset_fastembed_model_cache()

    await empty_repo.vector_store.aupsert_entry(
        entry_id="fallback_safe_row",
        source_type="lore",
        world_id="w1",
        title="Dock Rules",
        content="Curfew at midnight.",
    )
    conn = empty_repo.vector_store._connect()
    try:
        row = conn.execute(
            "SELECT embedding_fingerprint, embedding_blob FROM vector_entries WHERE id = 'fallback_safe_row'"
        ).fetchone()
        assert row["embedding_fingerprint"] == "local_hash|384"
        assert len(row["embedding_blob"]) == 384 * 4
    finally:
        conn.close()


# ------------------------------------------------------------------ #1 Migration: Zero-Downtime Startup Migration


@pytest.mark.asyncio
async def test_startup_fastembed_default_and_zero_downtime_migration(
    empty_repo: CantinaRepository,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CYBERCANTINA_DISABLE_AUTO_FASTEMBED", raising=False)
    settings_file = tmp_path / "cantina_settings.json"
    monkeypatch.setattr(config, "SETTINGS_FILE_PATH", settings_file)

    # 1. Unavailable fastembed leaves local_hash active without setting permanent opt-out
    app_cfg = AppSettings(embedding_profile=EmbeddingProfile(mode="local_hash"))
    task = await ensure_fastembed_default_and_migrate(
        empty_repo,
        app_cfg,
        settings_path=settings_file,
        probe_fastembed=lambda: False,
    )
    assert task is None
    assert app_cfg.embedding_profile.mode == "local_hash"
    assert empty_repo.providers.get_meta(FASTEMBED_MIGRATION_META_KEY) is None

    # 2. Existing local_hash rows migrate in background, keeping local_hash active until swap
    empty_repo.vector_store.upsert_entry(
        entry_id="mig_row_1",
        source_type="lore",
        world_id="w1",
        title="Pier 4",
        content="Owed credits at Pier 4.",
    )
    gate = asyncio.Event()

    async def fake_embed_batch(texts: list[str]) -> list[np.ndarray]:
        await gate.wait()
        return [np.ones(384, dtype=np.float32) / np.sqrt(384.0) for _ in texts]

    task = await ensure_fastembed_default_and_migrate(
        empty_repo,
        app_cfg,
        settings_path=settings_file,
        probe_fastembed=lambda: True,
        embed_batch=fake_embed_batch,
    )
    assert task is not None
    # Still local_hash mid-flight so live searches have zero RAG blackout
    assert app_cfg.embedding_profile.mode == "local_hash"

    gate.set()
    await task

    assert app_cfg.embedding_profile.mode == "fastembed"
    assert empty_repo.providers.get_meta(FASTEMBED_MIGRATION_META_KEY) == "1"
    assert settings_file.exists()
    conn = empty_repo.vector_store._connect()
    try:
        fp = conn.execute(
            "SELECT embedding_fingerprint FROM vector_entries WHERE id = 'mig_row_1'"
        ).fetchone()["embedding_fingerprint"]
        assert fp == f"fastembed|{FASTEMBED_MODEL_NAME}"
    finally:
        conn.close()

    # 3. Admin opt-out back to local_hash is respected on future restarts
    app_cfg.embedding_profile.mode = "local_hash"
    task2 = await ensure_fastembed_default_and_migrate(
        empty_repo,
        app_cfg,
        settings_path=settings_file,
        probe_fastembed=lambda: True,
    )
    assert task2 is None
    assert app_cfg.embedding_profile.mode == "local_hash"

    # 4. Fresh DB with 0 stale rows flips immediately; openai_compat is untouched
    empty_repo.providers.set_meta(FASTEMBED_MIGRATION_META_KEY, "")
    # Reset meta key by deleting row directly for clean fresh-install test
    conn = empty_repo._connect()
    try:
        conn.execute("DELETE FROM app_meta WHERE key = ?", (FASTEMBED_MIGRATION_META_KEY,))
        conn.execute("DELETE FROM vector_entries")
        conn.commit()
    finally:
        conn.close()

    oai_cfg = AppSettings(embedding_profile=EmbeddingProfile(mode="openai_compat"))
    await ensure_fastembed_default_and_migrate(
        empty_repo, oai_cfg, probe_fastembed=lambda: True
    )
    assert oai_cfg.embedding_profile.mode == "openai_compat"
    assert empty_repo.providers.get_meta(FASTEMBED_MIGRATION_META_KEY) == "skipped_openai_compat"


# ------------------------------------------------------------------ #3 + #1 Calibration: Multi-Query Max-Cosine & Lore Gate


@pytest.mark.asyncio
async def test_multi_query_max_cosine_preserves_orthogonal_rank1_hits(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unit(idx: int) -> np.ndarray:
        v = np.zeros(8, dtype=np.float32)
        v[idx] = 1.0
        return v

    # Orthogonal vectors for Topic A (dim 0), Topic B (dim 1), and a noisy blend (dims 0+1+2)
    query_map = {
        "debt at docks": unit(0),
        "stolen locket": unit(1),
    }

    async def fake_batch(texts, *, is_query: bool = False):
        vecs = [query_map.get(t, unit(7)) for t in texts]
        return vecs, "fastembed|BAAI/bge-small-en-v1.5"

    monkeypatch.setattr(vs_module, "embed_texts_with_fingerprint", fake_batch)
    monkeypatch.setattr(settings.embedding_profile, "mode", "fastembed")

    blend = np.array([0.45, 0.45, 0.77, 0, 0, 0, 0, 0], dtype=np.float32)
    blend /= float(np.linalg.norm(blend))

    store = empty_repo.vector_store
    fp = f"fastembed|{FASTEMBED_MODEL_NAME}"
    store.upsert_entry(
        entry_id="doc_debt",
        source_type="lore",
        world_id="w1",
        title="Pier Four Ledger",
        content="Owed credits recorded by dockmaster.",
        embedding=unit(0),
        embedding_fingerprint=fp,
    )
    store.upsert_entry(
        entry_id="doc_locket",
        source_type="lore",
        world_id="w1",
        title="Silver Pendant",
        content="Keepsake taken from the cabin.",
        embedding=unit(1),
        embedding_fingerprint=fp,
    )
    store.upsert_entry(
        entry_id="doc_blend",
        source_type="lore",
        world_id="w1",
        title="Harbor Rumor",
        content="Generic chatter around town.",
        embedding=blend,
        embedding_fingerprint=fp,
    )

    hits = await store.search_memories(
        queries=["debt at docks", "stolen locket"],
        mentioned_entities=[],
        world_id="w1",
        character_id="c1",
        campaign_id="camp1",
        valid_branch_turn_ids=[],
        top_k=2,
    )
    assert {h.id for h in hits} == {"doc_debt", "doc_locket"}


@pytest.mark.asyncio
async def test_remote_lore_cosine_gate_is_mode_aware(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = empty_repo.vector_store
    q_vec = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    # Cosine = 0.55 against q_vec, zero lexical overlap
    mid_vec = np.array([0.55, float(np.sqrt(1.0 - 0.55**2)), 0.0, 0.0], dtype=np.float32)
    # Cosine = 0.82 against q_vec, zero lexical overlap
    high_vec = np.array([0.82, float(np.sqrt(1.0 - 0.82**2)), 0.0, 0.0], dtype=np.float32)

    store.upsert_entry(
        entry_id="loc_mid",
        source_type="location_lore",
        world_id="w1",
        location_id="loc_remote",
        title="Mid Remote",
        content="Unrelated atmospheric detail.",
        embedding=mid_vec,
        embedding_fingerprint="local_hash|384",
    )

    async def fake_local_batch(texts, *, is_query: bool = False):
        return [q_vec for _ in texts], "local_hash|384"

    monkeypatch.setattr(vs_module, "embed_texts_with_fingerprint", fake_local_batch)
    local_hits = await store.search_memories(
        queries=["completely different words"],
        mentioned_entities=[],
        world_id="w1",
        character_id="c1",
        campaign_id="camp1",
        valid_branch_turn_ids=[],
        top_k=5,
    )
    assert [h.id for h in local_hits] == ["loc_mid"]

    # Now switch to dense neural mode (threshold 0.70): 0.55 is filtered, 0.82 passes
    fp_dense = f"fastembed|{FASTEMBED_MODEL_NAME}"
    store.upsert_entry(
        entry_id="loc_mid",
        source_type="location_lore",
        world_id="w1",
        location_id="loc_remote",
        title="Mid Remote",
        content="Unrelated atmospheric detail.",
        embedding=mid_vec,
        embedding_fingerprint=fp_dense,
    )
    store.upsert_entry(
        entry_id="loc_high",
        source_type="location_lore",
        world_id="w1",
        location_id="loc_remote",
        title="High Remote",
        content="Semantic synonym match.",
        embedding=high_vec,
        embedding_fingerprint=fp_dense,
    )

    async def fake_dense_batch(texts, *, is_query: bool = False):
        return [q_vec for _ in texts], fp_dense

    monkeypatch.setattr(vs_module, "embed_texts_with_fingerprint", fake_dense_batch)
    dense_hits = await store.search_memories(
        queries=["completely different words"],
        mentioned_entities=[],
        world_id="w1",
        character_id="c1",
        campaign_id="camp1",
        valid_branch_turn_ids=[],
        top_k=5,
    )
    assert [h.id for h in dense_hits] == ["loc_high"]


# ------------------------------------------------------------------ 5b: Query-First Tiered Phase 1 Entity Ranking


@pytest.mark.asyncio
async def test_phase1_query_first_entity_ranking_and_cap_60(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_entities = [f"District_{i}" for i in range(75)] + ["Pier 4 Manifest"]
    active_entities = ["Vex", "Main Bar", "Neon Lamp"]
    prioritized = select_prioritized_known_entities(
        user_message="Ask Vex about the Pier 4 Manifest we signed.",
        recent_turn_texts=["She glanced at the Neon Lamp."],
        active_scene_entities=active_entities,
        world_pool_entities=world_entities,
    )

    assert prioritized[0] in ("Vex", "Pier 4 Manifest")
    assert "Pier 4 Manifest" in prioritized[:2]
    assert "Neon Lamp" in prioritized[:4]
    assert len(prioritized) == len(world_entities) + len(active_entities)

    # Verify run_phase1_pre_analysis slices at PHASE1_KNOWN_ENTITIES_LIMIT (60)
    captured_prompts: list[str] = []

    async def fake_complete_structured(messages, schema_cls, **_kwargs):
        captured_prompts.append(messages[-1]["content"])
        return schema_cls(
            user_sentiment="inquisitive",
            subtext_interpretation="Checking manifest",
            mentioned_entities=["Pier 4 Manifest"],
            memory_search_queries=["Pier 4 Manifest"],
            spatial_intent="stay",
        )

    monkeypatch.setattr(
        "app.engine.phase1_pre.llm_client.complete_structured",
        fake_complete_structured,
    )
    user = seed_user(empty_repo)
    world = seed_world(empty_repo, owner_id=user.id)
    char = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Vex")
    await run_phase1_pre_analysis(
        user_message="Ask about the Pier 4 Manifest",
        character=char,
        active_location=world.locations[0],
        neighbors=[],
        known_entities=prioritized,
        present_characters=[char],
    )
    assert PHASE1_KNOWN_ENTITIES_LIMIT == 60
    assert len(captured_prompts) == 1
    assert "Pier 4 Manifest" in captured_prompts[0]
    assert "District_54" in captured_prompts[0]
    assert "District_74" not in captured_prompts[0]


@pytest.mark.asyncio
async def test_compaction_across_sibling_branches_preserves_superseded_turn_ids(
    empty_repo: CantinaRepository,
) -> None:
    _uid, world_id, char_id, camp_id, t_anc_id, t_a_id, t_b_id = (
        _setup_campaign_with_two_branches(empty_repo)
    )
    world = empty_repo.get_world(world_id)
    char = empty_repo.get_character(char_id)
    loc = world.locations[0]

    # Seed 3 aged ephemeral shards on the shared ancestor turn (created_at_depth=0, matching >= 3 batch threshold)
    anc_shard = MemoryShard(
        id="mem_aged_ephemeral",
        title="Dockside Vow",
        content="Swore never to cross the syndicate.",
        keywords=["syndicate", "vow"],
        origin="clerk_ephemeral",
        significance="vow",
        anchor_turn_id=t_anc_id,
        created_at_depth=0,
    )
    anc_shard_2 = MemoryShard(
        id="mem_aged_ephemeral_2",
        title="Dockside Signal",
        content="Noted the blue harbor lantern at curfew.",
        keywords=["lantern", "harbor"],
        origin="clerk_ephemeral",
        significance="commitment",
        anchor_turn_id=t_anc_id,
        created_at_depth=0,
    )
    anc_shard_3 = MemoryShard(
        id="mem_aged_ephemeral_3",
        title="Syndicate Courier",
        content="Recognized the courier's brass signet.",
        keywords=["courier", "signet"],
        origin="clerk_ephemeral",
        significance="revelation",
        anchor_turn_id=t_anc_id,
        created_at_depth=0,
    )
    await empty_repo.aupdate_campaign_character_memories(
        camp_id, char_id, [anc_shard, anc_shard_2, anc_shard_3], preserve_other_branches=False
    )

    t_a = empty_repo.get_turn_node(t_a_id)
    t_b = empty_repo.get_turn_node(t_b_id)

    # Compact on Branch A (ephemeral_lifespan_turns=1 triggers compaction at depth 2)
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=char,
        completed_turn=t_a,
        active_location=loc,
        neighbors=[],
        present_characters=[char],
        all_participants=[char],
        ephemeral_lifespan_turns=1,
    )
    # Compact the same ancestor shard on sibling Branch B
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=char,
        completed_turn=t_b,
        active_location=loc,
        neighbors=[],
        present_characters=[char],
        all_participants=[char],
        ephemeral_lifespan_turns=1,
    )

    raw_shards = empty_repo.get_raw_campaign_character_memories(camp_id, char_id)
    aged = next(s for s in raw_shards if s.id == "mem_aged_ephemeral")
    assert set(aged.superseded_at_turn_ids) >= {t_a_id, t_b_id}
    assert aged.superseded_at_turn_id is None

    # Ancestor branch still sees uncompacted ephemeral shard; neither Branch A nor B does
    anc_active = empty_repo.get_campaign_character_memories(
        camp_id, char_id, {t.id for t in empty_repo.get_branch_turn_chain(t_anc_id)}
    )
    assert any(s.id == "mem_aged_ephemeral" for s in (anc_active or []))

    for branch_tid in (t_a_id, t_b_id):
        b_active = empty_repo.get_campaign_character_memories(
            camp_id, char_id, {t.id for t in empty_repo.get_branch_turn_chain(branch_tid)}
        )
        assert all(s.id != "mem_aged_ephemeral" for s in (b_active or []))
        assert any(s.origin == "compacted" for s in (b_active or []))


def test_fastembed_bounds_threads_and_batch_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify FastEmbed loader caps ONNX threads and inference batch_size by default with env overrides."""
    from app.db.vector_math import _embed_fastembed_sync

    recorded: list[dict[str, Any]] = []

    class RecordingTextEmbedding:
        def __init__(self, **kwargs: Any) -> None:
            recorded.append({"init": kwargs})

        def passage_embed(self, texts: list[str], **kwargs: Any) -> list[np.ndarray]:
            recorded.append({"passage": kwargs, "count": len(texts)})
            return [np.array([1.0, 0.0], dtype=np.float32) for _ in texts]

    fake_mod = types.ModuleType("fastembed")
    fake_mod.TextEmbedding = RecordingTextEmbedding  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastembed", fake_mod)
    monkeypatch.setattr(settings.embedding_profile, "mode", "fastembed")
    monkeypatch.delenv("CYBERCANTINA_FASTEMBED_THREADS", raising=False)
    monkeypatch.delenv("CYBERCANTINA_FASTEMBED_BATCH_SIZE", raising=False)
    reset_fastembed_model_cache()

    _embed_fastembed_sync(["one passage", "two passage"], is_query=False)
    assert recorded[0]["init"]["threads"] in (1, 2)
    assert recorded[1]["passage"]["batch_size"] == 2

    # Env overrides take precedence
    recorded.clear()
    reset_fastembed_model_cache()
    monkeypatch.setenv("CYBERCANTINA_FASTEMBED_THREADS", "4")
    monkeypatch.setenv("CYBERCANTINA_FASTEMBED_BATCH_SIZE", "8")
    _embed_fastembed_sync(["override passage"], is_query=False)
    assert recorded[0]["init"]["threads"] == 4
    assert recorded[1]["passage"]["batch_size"] == 8

