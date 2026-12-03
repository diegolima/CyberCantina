"""Tests for Phase B: Verbatim Turn Recall, Elevation Budgets, and Provider Context Ceilings."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import ModelProfile
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.db.turn_verbatim import (
    build_turn_verbatim_index_specs,
    collect_missing_turn_verbatim_rows,
    extract_turn_id_from_vector_entry_id,
)
from app.engine.gm_talk import build_gm_context_and_messages
from app.engine.phase2_context import (
    elevate_compacted_episode_turns,
    pack_recalled_items_to_budget,
    resolve_actor_context_ceiling,
    resolve_effective_recall_prose_budget,
)
from app.engine.phase3_cognition import select_cognition_recalled_items
from app.providers.openrouter_catalog import openrouter_catalog_service
from app.providers.probe import probe_service
from app.providers.resolver import resolve_endpoint
from app.providers.seeder import TURN_VERBATIM_BACKFILL_META_KEY, ensure_turn_verbatim_backfill
from app.schemas.gm import GmMentionRef
from app.schemas.provider import ProviderModelInfo
from app.schemas.turn import RecalledMemoryItem
from app.services.zcc_campaign_io import extract_campaign_export_bundle, ingest_campaigns_atomic
from tests.factories import seed_minimal_scenario


# ---------------------------------------------------------------------------
# 1. Provider Context Ceilings & Recall Prose Budget Scaling
# ---------------------------------------------------------------------------


def test_openai_compat_ceiling_lookup_order_and_budget_scaling(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve OpenRouter/NanoGPT/OpenAI-compat context_length in catalog -> live probe -> DB cache order."""
    store = ProviderStore(empty_repo.db_path)
    created = store.create(
        name="NanoGPT Remote",
        type="nanogpt",
        scope="system",
        owner_id=None,
        color="neutral",
        is_enabled=True,
        base_url="https://nano-gpt.com/api/v1",
        bearer_token=None,
        network_restricted=False,
    )
    store.record_probe(
        created.id,
        models=[
            ProviderModelInfo(name="deepseek/deepseek-chat", context_length=65536),
        ],
        error_code=None,
        probed_at="2026-01-01T00:00:00+00:00",
    )

    profile = ModelProfile(
        provider_id=created.id,
        model="deepseek/deepseek-chat",
        max_tokens=2048,
        context_size=12288,  # legacy Ollama default must not win on openai_compat
    )
    profile = profile.model_copy(
        update={
            "resolved": resolve_endpoint(profile, user_id=None, role="actor", store=store),
        }
    )

    # DB cached_models fallback hits when probe_service cache is empty
    assert resolve_actor_context_ceiling(profile, provider_store=store) == (65536, 2048)

    # Live probe cache overrides DB cache
    probe_service._cache[(created.id, 1)] = (
        9999999999.0,
        SimpleNamespace(
            models=[ProviderModelInfo(name="deepseek/deepseek-chat", context_length=32768)]
        ),
    )
    assert resolve_actor_context_ceiling(profile, provider_store=store) == (32768, 2048)

    # Unknown model on OpenAI-compat uses 65,536 safety ceiling rather than clamping to 12288
    unknown_profile = profile.model_copy(update={"model": "unprobed/model-x"})
    assert resolve_actor_context_ceiling(unknown_profile, provider_store=store) == (65536, 2048)

    # OpenRouter catalog takes precedence for OpenRouter endpoints
    monkeypatch.setattr(
        openrouter_catalog_service,
        "get_cached_models_sync",
        lambda: [
            ProviderModelInfo(
                name="anthropic/claude-3.7-sonnet",
                context_length=131072,
            )
        ],
    )
    or_provider = store.create(
        name="OpenRouter Remote",
        type="openrouter",
        scope="system",
        owner_id=None,
        color="neutral",
        is_enabled=True,
        base_url="https://openrouter.ai/api/v1",
        bearer_token=None,
        network_restricted=False,
    )
    or_profile = ModelProfile(
        provider_id=or_provider.id,
        model="anthropic/claude-3.7-sonnet",
        max_tokens=4096,
    )
    or_profile = or_profile.model_copy(
        update={
            "resolved": resolve_endpoint(or_profile, user_id=None, role="actor", store=store),
        }
    )
    assert resolve_actor_context_ceiling(or_profile, provider_store=store) == (131072, 4096)

    # Budget auto-scaling by context ceiling (<32k/unknown -> 450, 32k-63k -> 900, >=64k -> 1200)
    assert resolve_effective_recall_prose_budget(450, has_user_override=False, actor_context_ceiling=None) == 450
    assert resolve_effective_recall_prose_budget(450, has_user_override=False, actor_context_ceiling=12288) == 450
    assert resolve_effective_recall_prose_budget(450, has_user_override=False, actor_context_ceiling=32768) == 900
    assert resolve_effective_recall_prose_budget(450, has_user_override=False, actor_context_ceiling=65536) == 1200
    # Explicit user override always wins
    assert resolve_effective_recall_prose_budget(300, has_user_override=True, actor_context_ceiling=131072) == 300


# ---------------------------------------------------------------------------
# 2. Whisper-Safe Index Spec Builder
# ---------------------------------------------------------------------------


def test_build_turn_verbatim_index_specs_handles_arrivals_mixed_and_private_whispers() -> None:
    """Verify arrival skipping, public sanitization, and private whisper isolation."""
    participants = {"c1": "Kira", "c2": "Vance"}

    # Synthetic arrival turn is never indexed
    assert (
        build_turn_verbatim_index_specs(
            turn_id="t_arr",
            depth_index=4,
            actor_id="__arrival__",
            speaker_label="Narrator",
            user_message="[Arrival] Kira walks in.",
            raw_prose="Kira enters.",
            participant_names_by_id=participants,
        )
        == []
    )

    # Mixed turn strips private whisper sensory cues from public turn_{tid} row
    mixed_specs = build_turn_verbatim_index_specs(
        turn_id="t_mix",
        depth_index=5,
        actor_id="c1",
        speaker_label="Kira",
        user_message='Hey team.\n@Vance: *glances away* "Meet at Dock 9."',
        raw_prose="Everyone nods around the table.",
        participant_names_by_id=participants,
        mentioned_entities=["Dock 9"],
    )
    assert len(mixed_specs) == 1
    assert mixed_specs[0].entry_id == "turn_t_mix"
    assert mixed_specs[0].character_id is None
    assert "glances away" not in mixed_specs[0].content
    assert "Meet at Dock 9." in mixed_specs[0].content

    # Single-recipient 100% private whisper turn scopes to turn_priv_{tid}
    priv_specs = build_turn_verbatim_index_specs(
        turn_id="t_priv1",
        depth_index=6,
        actor_id="c2",
        speaker_label="Vance",
        user_message="@Vance: Slip me the cipher key under the table.",
        raw_prose="Vance slides the obsidian token into your palm.",
        participant_names_by_id=participants,
    )
    assert len(priv_specs) == 1
    assert priv_specs[0].entry_id == "turn_priv_t_priv1"
    assert priv_specs[0].character_id == "c2"
    assert extract_turn_id_from_vector_entry_id(priv_specs[0].entry_id, "turn_verbatim") == "t_priv1"

    # Multi-recipient 100% private whisper emits distinct per-recipient IDs
    multi_priv = build_turn_verbatim_index_specs(
        turn_id="t_priv2",
        depth_index=7,
        actor_id="c1",
        speaker_label="Kira",
        user_message="@Kira: Check east exit.\n@Vance: Lock west vent.",
        raw_prose="Both nod quietly.",
        participant_names_by_id=participants,
    )
    assert [(s.entry_id, s.character_id) for s in multi_priv] == [
        ("turn_priv_t_priv2::c1", "c1"),
        ("turn_priv_t_priv2::c2", "c2"),
    ]
    assert extract_turn_id_from_vector_entry_id("turn_priv_t_priv2::c2", "turn_verbatim") == "t_priv2"


# ---------------------------------------------------------------------------
# 3. Vector Search Exclusion, Privacy, Deduplication, and Lore Balance
# ---------------------------------------------------------------------------


async def test_vector_search_turn_verbatim_scoping_dedup_and_lore_balance(
    empty_repo: CantinaRepository,
) -> None:
    """Verify turn_verbatim Zone 3 exclusion, whisper isolation, chunk/turn dedup, and lore reservation."""
    bundle = empty_repo.get_campaign_state_bundle(seed_minimal_scenario(empty_repo, with_lore=False, with_shards=False).campaign.id)
    world_id = bundle.campaign.world_id
    campaign_id = bundle.campaign.id
    turn0 = bundle.active_branch_turns[0]
    kira_id = bundle.campaign.character_id
    other_id = "char_vance"
    valid_turns = {turn0.id, "t_old", "t_wm", "t_priv", "t_other_branch"}

    # Public compacted turn at depth 1 (covered by chunk_1_3)
    await empty_repo.vector_store.aupsert_entry(
        entry_id="turn_t_old",
        source_type="turn_verbatim",
        world_id=world_id,
        campaign_id=campaign_id,
        anchor_turn_id="t_old",
        title="Turn 1 (Kira)",
        content="Pier Four warehouse ledger owes forty credits to Vesper.",
        keywords=["Pier Four", "Vesper"],
    )
    # Atomic event + overlapping episodic chunk for the same depth 1 turn
    await empty_repo.vector_store.aupsert_entry(
        entry_id="event_t_old",
        source_type="episodic_chunk",
        world_id=world_id,
        campaign_id=campaign_id,
        anchor_turn_id="t_old",
        title="Event 1",
        content="Pier Four ledger forty credits debt settled later.",
        keywords=["Pier Four", "Vesper"],
    )
    await empty_repo.vector_store.aupsert_entry(
        entry_id="chunk_1_3",
        source_type="episodic_chunk",
        world_id=world_id,
        campaign_id=campaign_id,
        anchor_turn_id="t_old",
        title="Episode 1 (Turns 1-3)",
        content="Summary covering Pier Four ledger and Vesper meeting.",
        keywords=["Pier Four"],
    )
    # Active Zone 3 working-window turn (must be excluded when in exclude_turn_ids)
    await empty_repo.vector_store.aupsert_entry(
        entry_id="turn_t_wm",
        source_type="turn_verbatim",
        world_id=world_id,
        campaign_id=campaign_id,
        anchor_turn_id="t_wm",
        title="Turn 12 (Kira)",
        content="Pier Four ledger currently open right in front of Vesper.",
        keywords=["Pier Four", "Vesper"],
    )
    # Private whisper turn scoped ONLY to other_id (must NEVER appear in Kira or shared_scene_items)
    await empty_repo.vector_store.aupsert_entry(
        entry_id="turn_priv_t_priv",
        source_type="turn_verbatim",
        world_id=world_id,
        campaign_id=campaign_id,
        character_id=other_id,
        anchor_turn_id="t_priv",
        title="Turn 2 (Vance)",
        content="Secret Pier Four ledger Vault Code 9944 Vesper whisper.",
        keywords=["Pier Four", "Vesper"],
    )
    # Distinct second compacted turn + eligible world lore entry
    await empty_repo.vector_store.aupsert_entry(
        entry_id="turn_t_turn0",
        source_type="turn_verbatim",
        world_id=world_id,
        campaign_id=campaign_id,
        anchor_turn_id=turn0.id,
        title="Turn 0 (Kira)",
        content="Dockyard invoice mention of Pier Four Vesper guild.",
        keywords=["Pier Four"],
    )
    await empty_repo.vector_store.aupsert_entry(
        entry_id="lore_dock_guild",
        source_type="lore",
        world_id=world_id,
        title="Dockside Ledger Guild",
        content="Harbor rules governing Pier Four tariffs.",
        keywords=["Pier Four"],
    )

    # Single-char search with eff_limit=3 and an eligible lore candidate reserves non-episodic slot & deduplicates t_old
    hits = await empty_repo.vector_store.search_memories(
        queries=["Pier Four ledger Vesper"],
        mentioned_entities=["Pier Four", "Vesper"],
        world_id=world_id,
        character_id=kira_id,
        campaign_id=campaign_id,
        valid_branch_turn_ids=valid_turns,
        exclude_turn_ids={"t_wm"},
        episodic_chunk_spans={"chunk_1_3": (1, 3)},
        turn_depth_by_id={"t_old": 1, turn0.id: 0, "t_wm": 12, "t_priv": 2},
        top_k=3,
    )
    hit_ids = [h.id for h in hits]
    assert "turn_t_wm" not in hit_ids
    assert "turn_priv_t_priv" not in hit_ids
    # Only one representative across turn_t_old / event_t_old / chunk_1_3
    t_old_cluster = [i for i in hit_ids if i in ("turn_t_old", "event_t_old", "chunk_1_3")]
    assert len(t_old_cluster) <= 1
    assert "lore_dock_guild" in hit_ids

    # Scoped multi-char search excludes whisper from shared_scene_items AND from Kira, but lets other_id see it
    scoped = await empty_repo.vector_store.search_memories_for_characters(
        queries=["Secret Pier Four ledger Vault Code 9944 Vesper whisper"],
        mentioned_entities=["Pier Four", "Vesper"],
        world_id=world_id,
        campaign_id=campaign_id,
        character_ids=[kira_id, other_id],
        valid_branch_turn_ids=valid_turns,
        present_turn_ids_by_char={
            kira_id: {turn0.id, "t_old", "t_wm", "t_priv"},
            other_id: {turn0.id, "t_old", "t_priv"},
        },
        exclude_turn_ids={"t_wm"},
        exclude_turn_ids_by_char={kira_id: {"t_wm"}, other_id: set()},
        episodic_chunk_spans={"chunk_1_3": (1, 3)},
        turn_depth_by_id={"t_old": 1, turn0.id: 0, "t_wm": 12, "t_priv": 2},
        top_k=4,
    )
    assert "turn_priv_t_priv" not in [h.id for h in scoped.shared_scene_items]
    assert "turn_priv_t_priv" not in [h.id for h in scoped.by_character[kira_id]]
    assert "turn_priv_t_priv" in [h.id for h in scoped.by_character[other_id]]
    assert "lore_dock_guild" in [h.id for h in scoped.by_character[kira_id]]


# ---------------------------------------------------------------------------
# 4. Elevation, Rank-0 Budget Cap, and Phase 3 Cognition Clamp
# ---------------------------------------------------------------------------


def test_elevation_full_roster_whispers_rank0_cap_and_cognition_clamp(
    empty_repo: CantinaRepository,
) -> None:
    """Verify dynamic elevation without chunks, absent-character whisper scrubbing, Rank-0 55% cap, and <=300 cognition clamp."""
    bundle = empty_repo.get_campaign_state_bundle(seed_minimal_scenario(empty_repo, with_lore=False, with_shards=False).campaign.id)
    turn0 = bundle.active_branch_turns[0]
    kira_id = bundle.campaign.character_id
    kira = empty_repo.get_character(kira_id)
    absent_bob_id = "char_bob_absent"

    long_prose = "Meet me behind the turbine room at midnight. " + ("Detailed tactical note. " * 25)
    t_past = turn0.model_copy(
        update={
            "id": "turn_past_1",
            "depth_index": 2,
            "actor_id": kira_id,
            "user_message": "Public question about turbines.\n@Bob: *secret handshake* Whispered key for Bob only.",
            "raw_prose": long_prose,
        }
    )

    items = [
        RecalledMemoryItem(
            id="turn_turn_past_1",
            source_type="turn_verbatim",
            title="Turn 2 (Kira)",
            content="Stored turn snippet",
            score=10.0,
        ),
        RecalledMemoryItem(
            id="event_turn_past_1",
            source_type="episodic_chunk",
            title="Event 2",
            content="Stored event snippet",
            score=8.0,
        ),
    ]

    # Elevates directly from branch_turns even when episodic_chunks=[] AND strips @Bob whisper using character_name_map!
    elevated_wide = elevate_compacted_episode_turns(
        recalled_items=items,
        episodic_chunks=[],
        branch_turns=[turn0, t_past],
        queries=["turbine room midnight"],
        mentioned_entities=[],
        target_character_id=kira_id,
        present_characters=[kira],
        character_name_map={kira_id: kira.name, absent_bob_id: "Bob"},
        max_user_chars=300,
        max_prose_chars=800,
    )
    assert len(elevated_wide) == 2
    assert "[Elevated Turn 2 Recall" in elevated_wide[0].content
    assert "secret handshake" not in elevated_wide[0].content
    assert "Whispered key for Bob only" not in elevated_wide[0].content
    assert "Public question about turbines." in elevated_wide[0].content
    assert len(elevated_wide[0].content) > 400
    assert "[Elevated Turn 2 Recall" in elevated_wide[1].content

    # Rank 0 <= 55% budget cap leaves budget room for Rank 1+ when multiple items exist
    huge_rank0 = RecalledMemoryItem(
        id="turn_huge",
        source_type="turn_verbatim",
        title="Turn 2",
        content=("Wordy verbatim dialogue memory chunk. " * 45),
        short_content="Turn 2 short recap.",
        score=9.5,
    )
    lore_rank1 = RecalledMemoryItem(
        id="lore_other",
        source_type="lore",
        title="Harbor Law",
        content="Short statute entry.",
        short_content="Harbor Law: no weapons past Pier 4.",
        score=7.0,
    )
    packed = pack_recalled_items_to_budget([huge_rank0, lore_rank1], token_budget=450)
    assert len(packed) == 2
    assert packed[0].render_form == "full"
    assert len(packed[0].content) < len(huge_rank0.content)
    assert packed[1].id == "lore_other"

    # Phase 3 Cognition clamps elevated verbatim turns <= 300 chars before packing
    cog_packed = select_cognition_recalled_items(
        shared_scene_items=[
            RecalledMemoryItem(
                id="turn_long_cog",
                source_type="turn_verbatim",
                title="Turn 2",
                content="A" * 650,
                short_content="Short recap.",
                score=8.0,
            ),
            RecalledMemoryItem(
                id="chunk_elev_cog",
                source_type="episodic_chunk",
                title="Ep 1",
                content="Synopsis [Elevated Turn 1 Recall — " + ("B" * 500) + "]",
                short_content="Ep 1 short.",
                score=7.5,
            ),
        ],
        character_recalled_items=[],
        token_budget=900,
    )
    for item in cog_packed:
        assert len(item.content) <= 300


# ---------------------------------------------------------------------------
# 5. Backfill, Reindex, .zcc Export/Import, and GM Talk Turn Recap
# ---------------------------------------------------------------------------


async def test_backfill_reindex_zcc_roundtrip_and_gm_talk(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify startup backfill idempotency, VectorStore.reindex, .zcc export/import, and GM Talk Turn Recap."""
    seeded = seed_minimal_scenario(empty_repo, with_lore=False, with_shards=False)
    bundle = empty_repo.get_campaign_state_bundle(seeded.campaign.id)
    campaign_id = bundle.campaign.id
    turn0 = bundle.active_branch_turns[0]
    kira_id = bundle.campaign.character_id

    # Commit a real turn directly via turns repo (simulating legacy pre-v0.56 turn without turn_verbatim vector)
    t1 = empty_repo.save_turn_node(
        turn_id="turn_legacy_1",
        campaign_id=campaign_id,
        parent_turn_id=turn0.id,
        depth_index=1,
        user_message="Ask about the obsidian compass.",
        actor_id=kira_id,
        raw_prose="The obsidian compass needle points toward the sunken spire.",
        cognition=turn0.cognition,
        pre_turn=turn0.pre_turn,
        world_snapshot=turn0.world_snapshot,
        character_state=turn0.character_state,
        recalled_items=[],
    )

    conn = empty_repo.vector_store._connect()
    try:
        assert collect_missing_turn_verbatim_rows(conn, campaign_id=campaign_id)
    finally:
        conn.close()

    # Manual reindex populates missing turn_verbatim row(s)
    await empty_repo.vector_store.reindex()
    conn = empty_repo.vector_store._connect()
    try:
        rows = conn.execute(
            "SELECT id, source_type, content FROM vector_entries WHERE campaign_id = ? AND source_type = 'turn_verbatim'",
            (campaign_id,),
        ).fetchall()
    finally:
        conn.close()
    assert any(r["id"] == f"turn_{t1.id}" for r in rows)

    # Export bundle omits turn_verbatim rows; import rebuilds them cleanly with remapped turn IDs
    owner_id = seeded.user.id
    extracted = extract_campaign_export_bundle(empty_repo, campaign_id, owner_id=owner_id)
    exported_vectors = extracted.campaign_payload.get("vectors", [])
    assert all(v.get("source_type") != "turn_verbatim" for v in exported_vectors)

    world = empty_repo.get_world(bundle.campaign.world_id)
    id_remap = {
        world.id: world.id,
        kira_id: kira_id,
        **{loc.id: loc.id for loc in world.locations},
    }
    if bundle.campaign.persona_id:
        id_remap[bundle.campaign.persona_id] = bundle.campaign.persona_id
    imported_names, import_errs = ingest_campaigns_atomic(
        empty_repo,
        campaigns_data=[extracted.campaign_payload],
        user_id=owner_id,
        id_remap=id_remap,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert import_errs == []
    assert len(imported_names) == 1
    imported_camp = next(
        c
        for c in empty_repo.list_campaigns(owner_id=owner_id)
        if c.id != campaign_id and c.name == imported_names[0]
    )
    imported_id = imported_camp.id
    conn = empty_repo.vector_store._connect()
    try:
        imported_rows = conn.execute(
            "SELECT id, anchor_turn_id FROM vector_entries WHERE campaign_id = ? AND source_type = 'turn_verbatim'",
            (imported_id,),
        ).fetchall()
    finally:
        conn.close()
    assert imported_rows
    assert all(r["id"] == f"turn_{r['anchor_turn_id']}" for r in imported_rows)
    assert all(r["anchor_turn_id"] != t1.id for r in imported_rows)

    # Startup ensure_turn_verbatim_backfill runs once when enabled and skips once marker is stored
    monkeypatch.setenv("CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL", "0")
    conn = empty_repo.vector_store._connect()
    try:
        conn.execute("DELETE FROM vector_entries WHERE source_type = 'turn_verbatim'")
        conn.commit()
    finally:
        conn.close()

    task = await ensure_turn_verbatim_backfill(empty_repo, batch_size=8)
    assert task is not None
    await task
    assert ProviderStore(empty_repo.db_path).get_meta(TURN_VERBATIM_BACKFILL_META_KEY) == "1"
    # Second call is a no-op once meta marker exists
    assert await ensure_turn_verbatim_backfill(empty_repo, batch_size=8) is None

    # GM Talk surfaces recalled turn_verbatim hits as Turn Recap (and deduplicates against pinned turns)
    prep = await build_gm_context_and_messages(
        empty_repo,
        campaign_id=campaign_id,
        owner_id=owner_id,
        user_message="What happened with the obsidian compass?",
        mentions=[],
        working_memory_turns=12,
        context_size=8192,
        gm_max_tokens=1024,
        resolved_prompts={},
    )
    prompt_text = "\n".join(str(m.get("content", "")) for m in prep.messages)
    assert "[Turn Recap]" in prompt_text
    assert any(s.kind == "episodic" and s.id == f"turn_{t1.id}" for s in prep.retrieved_sources)

    # When @Turn 1 is already pinned, Turn Recap for turn_legacy_1 is deduplicated
    prep_pinned = await build_gm_context_and_messages(
        empty_repo,
        campaign_id=campaign_id,
        owner_id=owner_id,
        user_message="What happened with the obsidian compass in @Turn 1?",
        mentions=[GmMentionRef(kind="turn", id=t1.id, label="Turn 1")],
        working_memory_turns=12,
        context_size=8192,
        gm_max_tokens=1024,
        resolved_prompts={},
    )
    pinned_prompt_text = "\n".join(str(m.get("content", "")) for m in prep_pinned.messages)
    assert f"[Turn Recap] Turn {t1.depth_index}" not in pinned_prompt_text
    assert not any(s.kind == "episodic" and s.id == f"turn_{t1.id}" for s in prep_pinned.retrieved_sources)
    assert any(s.kind == "turn" and s.id == t1.id for s in prep_pinned.pinned_sources)


def test_turn_verbatim_ignores_narrator_guidance_even_with_narrator_character() -> None:
    """Defense-in-depth: build_turn_verbatim_index_specs never indexes @narrator: lines."""
    specs = build_turn_verbatim_index_specs(
        turn_id="turn_n_1",
        depth_index=4,
        actor_id="char_elena",
        speaker_label="Elena",
        user_message=(
            "I scan the corridor.\n"
            "@narrator: Do not repeat cybernetic metaphors.\n"
            '@Narrator: "Secret should not leak."'
        ),
        raw_prose="Elena sweeps her gaze across the bulkhead.",
        participant_names_by_id={
            "char_elena": "Elena",
            "char_narrator": "Narrator",
        },
        mentioned_entities=["Corridor"],
    )
    assert len(specs) == 1
    assert specs[0].entry_id == "turn_turn_n_1"
    assert specs[0].character_id is None
    assert "Do not repeat cybernetic metaphors." not in specs[0].content
    assert "Secret should not leak." not in specs[0].content
    assert "I scan the corridor." in specs[0].content

