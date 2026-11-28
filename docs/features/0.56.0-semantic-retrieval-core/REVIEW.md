---
feature: semantic-retrieval-core
target_version: 0.56.0
document_type: review
status: completed
last_updated: 2026-11-29
---

# Pre-Implementation Architectural Review — Phase A: Semantic Retrieval Core

## Architectural Traps & Mitigations

### 1. Silent RAG Blackout on Upgrade & Mid-Migration Consistency (`#1`)
- **Trap:** `VectorStore.search_memories` and `search_memories_for_characters` (`backend/app/db/vector_store.py:534-536`, `691-693`) strictly skip every row whose `embedding_fingerprint` is non-NULL and differs from `current_embedding_fingerprint()`. Simply changing `EmbeddingProfile.mode` default to `"fastembed"` would immediately cause **zero RAG results** on every existing `local_hash|384` database until an admin clicked Reindex. Moreover, running `vector_store.reindex()` row-by-row while `local_hash` is still active would overwrite rows one at a time, making each row invisible to `local_hash` mid-migration.
- **Mitigation:**
  - Keep `EmbeddingProfile.mode`'s Pydantic field default as `"local_hash"` (also keeps unit tests fast and deterministic without ONNX downloads).
  - Run a one-shot startup check (`ensure_fastembed_default_and_migrate`) guarded by `app_meta` key `fastembed_default_migrated_v1`:
    - Leave `"openai_compat"` untouched and mark migrated.
    - For fresh installs (no persisted settings / no existing vectors), immediately enable `"fastembed"`, persist `cantina_settings.json`, and stamp `app_meta`.
    - For existing `"local_hash"` installs with existing `vector_entries`, keep `settings.embedding_profile.mode = "local_hash"` serving searches while computing `fastembed|BAAI/bge-small-en-v1.5` vectors in memory in batches off the event loop (`asyncio.to_thread`). Once all batches succeed, apply the new blobs + fingerprints in one short SQLite transaction, flip `settings.embedding_profile.mode = "fastembed"`, persist `cantina_settings.json`, and stamp `app_meta`. Zero RAG downtime during migration, and an admin who later chooses `"local_hash"` is never overridden.
  - Also ensure legacy `NULL`-fingerprint rows on pre-existing DBs are not mis-stamped as `fastembed` if they were actually `local_hash` (only stamp `NULL` rows as `local_hash|384` or reindex them).

### 2. Event-Loop Blocking, Concurrent Lazy-Init Race & Fingerprint Poisoning (`#1`)
- **Trap:** In `backend/app/db/vector_math.py:329-343`, `TextEmbedding()` and `_FASTEMBED_MODEL.embed([text])` execute synchronously inside `async def embed_text()`. Under `asyncio.gather` (e.g., character creation, shard batching), multiple coroutines race on `_FASTEMBED_MODEL is None`, and ONNX inference stalls the uvicorn event loop. Worse, the `except Exception:` fallback returns `compute_local_hash_embedding(...)`, while `VectorStore.upsert_entry` stamps the row with `current_embedding_fingerprint()` (`"fastembed|..."`)—silently mixing hash vectors and ONNX vectors in the same space.
- **Mitigation:**
  - Protect `_FASTEMBED_MODEL` lazy creation with a `threading.Lock`, load with explicit `model_name="BAAI/bge-small-en-v1.5"` and `cache_dir=os.environ.get("FASTEMBED_CACHE_PATH") or None`, and run both initialization and `.query_embed()` / `.passage_embed()` inside `asyncio.to_thread`.
  - Introduce `embed_texts_with_fingerprint(texts, *, is_query=False) -> tuple[list[np.ndarray], str]` so fallback vectors always return `f"local_hash|{dims}"` and callers (`upsert_entry`, `aupsert_entry`, `reindex`) stamp the **actual** fingerprint produced.

### 3. Preserving `embed_text` Monkeypatch Seams (`repository.py` & `vector_store.py`)
- **Trap:** `AGENTS.md` and existing tests monkeypatch `app.db.repository.embed_text` or `app.db.vector_store.embed_text` (or `vector_math.embed_text`). If `VectorStore` and `character_versions.py` bypass `embed_text` by calling a brand-new `embed_texts` directly, existing `monkeypatch.setattr(vs_module, "embed_text", ...)` tests will silently miss the mock!
- **Mitigation:**
  - Keep `embed_text` on `vector_math.py`, re-exported by `vector_store.py` and `repository.py`.
  - In `VectorStore` / `character_versions.py`, route single-text or batch embedding through a helper that checks whether the module-level `embed_text` symbol differs from the original `vector_math.embed_text` (or resolves via `vs_module.embed_text` / `repo_module.embed_text` when monkeypatched), falling back to per-item `embed_text` calls when mocked while using fast batched `embed_texts_with_fingerprint` in production.

### 4. BGE Cosine Anisotropy & Remote Lore Leakage (`#1`)
- **Trap:** `VectorStore._rank_candidate_rows_hybrid` (`vector_store.py:326-332`) allows zero-lexical-overlap remote `location_lore` and `container_lore` into the candidate pool whenever `cosine_sim >= 0.35`. Under `local_hash`, unrelated texts have cosine ~`0.0`. Under `BAAI/bge-small-en-v1.5`, unrelated English sentences regularly score `0.45–0.65`, which would flood Zone 4 with irrelevant remote location/container lore on every turn.
- **Mitigation:**
  - Use a mode-aware threshold in `_rank_candidate_rows_hybrid`: `0.35` when `settings.embedding_profile.mode == "local_hash"` (or when vector space falls back to `local_hash`), and `0.70` when using dense neural embeddings (`fastembed` / `openai_compat`).
  - Use asymmetric `query_embed` vs. `passage_embed` for `fastembed` (`BAAI/bge-small-en-v1.5` specifically prepends the retrieval instruction on queries via `query_embed`).

### 5. Multi-Topic Query Math: Max-Cosine vs. Multi-List RRF (`#3`)
- **Trap:** Summing RRF (`Σ 1/(60 + rank_i)`) across 3–4 separate query lists hurts single-topic precision: an exact Rank-1 match on Query A that is irrelevant (#200) to Queries B and C scores `1/61 + 1/260 + 1/260 ≈ 0.0241`, losing to a generic mediocre turn ranked #5 on two lists (`2/65 ≈ 0.0308`). It also turns 1:1 lexical/semantic RRF into 1:4 semantic dominance and breaks `mmr_select` / `compute_dynamic_max` expectations. Furthermore, sequential `embed_text()` calls add 3–4 HTTP round-trips for `openai_compat` users.
- **Mitigation:**
  - Batch-embed unique query strings in one `embed_texts(unique_queries, is_query=True)` call.
  - Score each document by `max_q dot(q_vec, doc_vec)` (OR semantics), seed the MMR pool with top-2 hits per sub-query (deduplicated, capped at `mmr_pool_size=16`), and keep the existing 1:1 `fuse_rrf(keyword_ranked, embedding_ranked, k=60)` contract intact.

### 6. Legacy Shard ID & Scalar Supersession Migration (`5a` + `5c`)
- **Trap:** Existing DBs have `vector_entries` rows keyed as `shard_{campaign_id}_{character_id}_{idx}` and `MemoryShard` JSON / `vector_entries` rows with scalar `superseded_at_turn_id` only. Switching to `shard_{campaign_id}_{character_id}_{shard.id}` without cleaning up legacy positional rows would leave **duplicate** shard rows in `vector_entries`! Likewise, forgetting either `clerk/memories.py:384` OR `clerk/pipeline.py:1888` (40-turn compaction), or forgetting branch deletion (`turns.py`, `base.py`) or `.zcc` export/import (`zcc_campaign_io.py`), would break branch isolation.
- **Mitigation:**
  - In `update_campaign_character_memories`, delete any `vector_entries` rows for `(campaign_id, character_id, source_type='character_shard')` whose `id` is not in the desired canonical `shard_{campaign_id}_{character_id}_{shard.id}` set — this automatically prunes removed shards AND cleans up legacy `_{idx}` rows on the first write while keeping unchanged canonical rows untouched.
  - Read both `superseded_at_turn_id` and `superseded_at_turn_ids` everywhere (`MemoryShard`, `_is_shard_active_on_branch`, `VectorStore`, `base.py`, `turns.py`, `zcc_campaign_io.py`); write new supersessions by appending to `superseded_at_turn_ids` (leaving `superseded_at_turn_id` untouched or `None` for newly superseded multi-branch shards, while still honoring legacy scalar values on read and cleaning both on branch delete / `.zcc` export).

### 7. Secret Leakage Guard in Phase 1 Entity Ranking (`5b`)
- **Trap:** Adding query-first lexical matching and expanding `known_entities` sources (props, episodic chunk keywords) could accidentally leak `secret` `lore_nodes` tags or unrevealed hidden `LocationProp` names into Phase 1 if secret filtering happens *after* ranking or if `world.containers` / `active_location.props` aren't filtered.
- **Mitigation:**
  - Collect `known_entities` strictly from non-secret lore (`category != "secret"`), visible props (`not prop.is_hidden or prop.id in revealed_prop_ids`), present characters, items, shard keywords, locations, and episodic chunk keywords *before* running `select_prioritized_known_entities(...)`. Secrets never enter the candidate pool.

### 8. Docker Build & Offline Unit-Test Hygiene
- **Trap:** `backend/Dockerfile` running as `USER cantina` would fail or re-download on every container restart if `fastembed` caches weights to `/root/.cache` during build instead of a shared readable `FASTEMBED_CACHE_PATH`. Meanwhile, `pytest` runs inside `.venv` (which includes `fastembed`) must not make HuggingFace network requests during unit tests.
- **Mitigation:**
  - Set `ENV FASTEMBED_CACHE_PATH=/app/.fastembed_cache` in `backend/Dockerfile`, pre-populate `BAAI/bge-small-en-v1.5` before `chown -R cantina:cantina /app /data`, and ensure unit tests keep `EmbeddingProfile.mode = "local_hash"` by default and mock `TextEmbedding` when testing `fastembed` startup/embedding paths.

### 9. Layer Boundaries (`tach.toml`) & Generated Architecture Docs
- **Mitigation:** Keep all schema changes in leaf `schemas/character.py`, all embedding math in `db/vector_math.py`, all DB/vector persistence in `db/vector_store.py` and `db/repos/`, and all Phase 1 entity prioritization in `engine/phase1_pre.py`. Re-run `tach check`, `ruff check`, `arch:check`, and `scripts/generate_arch_docs.py` before completion.
