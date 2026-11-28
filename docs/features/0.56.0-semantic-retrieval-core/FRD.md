---
feature: semantic-retrieval-core
target_version: 0.56.0
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Phase A: Semantic Retrieval Core

## 1. Overview & Motivation

An audit of CyberCantina's long-term memory retrieval pipeline identified several zero-extra-LLM-call gaps explaining why recall lags in multi-hundred-turn campaigns:

1. **Non-semantic default embeddings (`local_hash`)**: `EmbeddingProfile.mode` defaults to `"local_hash"` (384-dim `blake2b` n-gram feature hashing), which has zero synonymy — e.g., querying *"the debt at the docks"* misses a memory mentioning *"owed credits at Pier 4"*.
2. **Query blurring**: `VectorStore.search_memories` and `VectorStore.search_memories_for_characters` join all Phase 1 `memory_search_queries` + `user_message` into a single string before embedding, averaging orthogonal topics into one muddy vector.
3. **O(N) shard re-embedding & non-branch-safe shard supersession**: `update_campaign_character_memories` deletes and re-embeds all shards across all branches on every memory write with unstable positional vector IDs (`shard_{campaign_id}_{character_id}_{idx}`), while both `clerk/memories.py` and 40-turn compaction in `clerk/pipeline.py` overwrite a scalar `superseded_at_turn_id` that lets sibling branches resurrect or undo each other's supersessions.
4. **Blind Phase 1 entity truncation**: `phase1_pre.py` truncates `known_entities[:30]` on a static list ordered with all `world.locations` and `world.lore_nodes` ahead of character inventory, shard keywords, visible props, and late-campaign Major Events — hiding cold long-term entities from Phase 1 query generation.

To keep delivery focused and verifiable, the Tier 1 recall roadmap is split into two packages:
- **Phase A (this package — `semantic-retrieval-core`)**: Workstreams 1–4 below (shard infra, `fastembed` default + safe migration, batched multi-query max-cosine retrieval, and query-first Phase 1 entity ranking).
- **Phase B (follow-up package — out of scope for implementation here)**: Verbatim turn indexing (`turn_verbatim`), whisper-safe re-hydration, dynamic elevation budget scaling, and probed `openai_compat` context ceilings (captured as an architectural blueprint in Section 6 for continuity).

---

## 2. Workstream 1 — Incremental Shard Embeddings & Branch-Safe Supersession (Items 5a + 5c)

### 2.1 Stable Shard Vector IDs & Incremental Embedding Reuse (`5a`)
- **Target**: `backend/app/db/repos/character_versions.py` (`update_campaign_character_memories`, `aupdate_campaign_character_memories`, `update_character`), `backend/app/db/repos/characters.py`, `backend/app/schemas/character.py`.
- **Stable Keys**:
  - Guarantee every `MemoryShard` has a non-empty stable `shard.id` before indexing.
  - Replace positional campaign shard vector IDs `f"shard_{campaign_id}_{character_id}_{idx}"` with stable `shard.id`-anchored IDs: `f"shard_{campaign_id}_{character_id}_{shard.id}"`.
- **Incremental Diffing (O(Δ) writes)**:
  - Before computing embeddings in `aupdate_campaign_character_memories`, load existing `vector_entries` rows for `(campaign_id, character_id, source_type='character_shard')` including `id`, `title`, `content`, `keywords_json`, `embedding_blob`, `embedding_fingerprint`, `anchor_turn_id`, `superseded_at_turn_id`, and `superseded_at_turn_ids_json`.
  - Reuse an existing `embedding_blob` whenever `(title, content, keywords_json)` matches **AND** `embedding_fingerprint == current_embedding_fingerprint()`.
  - Compute embeddings (via batched `embed_texts`) **only** for new, edited, or stale-fingerprint shards.
  - Inside `update_campaign_character_memories`, upsert new/changed rows (including metadata-only updates such as supersession turn lists without recomputing vectors), delete removed shard IDs and any legacy positional `shard_{campaign_id}_{character_id}_{idx}` rows that are no longer canonical, and leave unchanged rows untouched.
- **Fingerprint Guard on Base Character Edits**:
  - Update `update_character` (`character_versions.py`) so its `existing_shard_blobs` cache also verifies `embedding_fingerprint == current_embedding_fingerprint()` before reusing a blob.

### 2.2 Branch-Safe Shard Supersession (`5c`)
- **Targets**: `backend/app/schemas/character.py`, `backend/app/db/schema.sql`, `backend/app/db/repos/schema_init.py`, `backend/app/db/repos/characters.py`, `backend/app/db/repos/character_versions.py`, `backend/app/db/repos/base.py`, `backend/app/db/repos/turns.py`, `backend/app/db/vector_store.py`, `backend/app/engine/clerk/memories.py`, `backend/app/engine/clerk/pipeline.py`, `backend/app/services/zcc_campaign_io.py`.
- **Append-Only Branch Tombstones on Shards**:
  - Add `superseded_at_turn_ids: list[str] = Field(default_factory=list)` to `MemoryShard` (`backend/app/schemas/character.py`), preserving backward-compatible reads of legacy scalar `superseded_at_turn_id: str | None = None`.
  - Add `superseded_at_turn_ids_json TEXT NULL` column to `vector_entries` in `backend/app/db/schema.sql` plus an idempotent `ALTER TABLE vector_entries ADD COLUMN superseded_at_turn_ids_json TEXT NULL` migration in `backend/app/db/repos/schema_init.py`.
  - Helper `_shard_superseded_turn_ids(shard)` / `_row_superseded_turn_ids(row)` merges non-empty scalar `superseded_at_turn_id` and list `superseded_at_turn_ids` deduplicated in order.
- **Both Supersession Sites Fixed**:
  - `backend/app/engine/clerk/memories.py` (semantic/explicit supersession): append `completed_turn.id` to `superseded_at_turn_ids` (preserving existing entries across sibling branches) rather than overwriting `superseded_at_turn_id`.
  - `backend/app/engine/clerk/pipeline.py` (40-turn ephemeral memory compaction): append `completed_turn.id` to `superseded_at_turn_ids` across all compacted `aged_indices` rather than overwriting `superseded_at_turn_id`.
- **Branch Activity, Deletion & Export/Import Consistency**:
  - `CantinaRepository._is_shard_active_on_branch(shard, valid_turn_ids)`: returns `False` if any ID in the merged supersession set is in `valid_turn_ids`.
  - `VectorStore.search_memories` and `VectorStore.search_memories_for_characters`: reject any row whose merged supersession IDs intersect `valid_turns`.
  - `delete_branch_from_turn` (`turns.py`) / campaign deletion (`base.py`): prune deleted `turn_ids` from `superseded_at_turn_ids_json` on `vector_entries` and `superseded_at_turn_ids` in `campaign_character_memories` (in addition to clearing legacy scalar `superseded_at_turn_id`), so undoing or deleting a branch cleanly un-supersedes ancestor shards.
  - `.zcc` campaign export/import (`zcc_campaign_io.py`): filter/remap `superseded_at_turn_ids` in `campaign_character_memories` and `superseded_at_turn_ids_json` in `vector_entries` using `exported_turn_ids` / `id_remap`.

---

## 3. Workstream 2 — `fastembed` Default, Hardening, Docker Pre-Baking & Zero-Downtime Migration (Item #1)

### 3.1 Pinned ONNX Model, Asymmetric Embeddings & Thread-Safe Async Execution
- **Targets**: `backend/app/db/vector_math.py`, `backend/app/db/vector_store.py`, `backend/app/db/repository.py`, `backend/app/config.py`.
- **Model Pinning**:
  - Pin `FASTEMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"` (384-dim, zero-config in Admin UI).
  - Update `current_embedding_fingerprint()` for `mode == "fastembed"` to return `f"fastembed|{FASTEMBED_MODEL_NAME}"` (replacing `"fastembed|default"`).
  - Use asymmetric retrieval embeddings when calling `fastembed`: `model.query_embed(texts)` when `is_query=True` and `model.passage_embed(texts)` when `is_query=False` (or equivalent documented `fastembed` API).
- **Non-Blocking Event Loop & Init Safety**:
  - Guard lazy `_FASTEMBED_MODEL` initialization with a dedicated `threading.Lock` and support optional `FASTEMBED_CACHE_PATH` (env var) passed as `cache_dir`.
  - Execute model load and ONNX embedding inference inside `asyncio.to_thread(...)` so concurrent requests never block the FastAPI event loop or race during initialization.
- **Batched `embed_texts` & Zero Fingerprint Poisoning on Fallback**:
  - Add batched `embed_texts(texts: Sequence[str], *, is_query: bool = False) -> list[np.ndarray]` plus an internal/explicit result helper (e.g., `embed_texts_with_fingerprint(...) -> tuple[list[np.ndarray], str]`) that returns the **actual** embedding space produced:
    - `fastembed`: uses `fastembed` batch embedding (`fastembed|BAAI/bge-small-en-v1.5`), and if `fastembed` fails or is unavailable at runtime, falls back to `compute_local_hash_embedding` while reporting `f"local_hash|{dims}"` (NEVER stamping fallback vectors as `fastembed|...`).
    - `openai_compat`: sends batched `input: list[str]` to Ollama `/api/embed` or OpenAI `/v1/embeddings`; on failure falls back to `compute_local_hash_embedding` and reports `f"local_hash|{dims}"`.
    - `local_hash`: computes `compute_local_hash_embedding` and reports `f"local_hash|{dims}"`.
  - Update `VectorStore.upsert_entry`, `aupsert_entry`, and `reindex` to store the actual fingerprint returned by the embedding call (`actual_fp`), preventing vector-space poisoning on bare-metal/air-gapped fallback.
  - Keep `embed_text(text: str)` and `embed_text_sync(text: str)` intact and monkeypatch-compatible on `app.db.vector_math`, `app.db.vector_store`, and `app.db.repository`.

### 3.2 Docker Weight Pre-Baking
- **Target**: `backend/Dockerfile`.
- Configure `ENV FASTEMBED_CACHE_PATH=/app/.fastembed_cache` (or `/opt/fastembed_cache`) during image build, pre-download `BAAI/bge-small-en-v1.5` via a build-time `RUN python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='BAAI/bge-small-en-v1.5')"` step after installing `.[embeddings]`, and ensure `chown -R cantina:cantina` covers the cache directory before `USER cantina`. Containers start instantaneously with zero runtime HuggingFace download.

### 3.3 Startup Default & Zero-Downtime One-Shot Migration
- **Targets**: `backend/app/config.py`, `backend/app/providers/seeder.py` (or dedicated embedding migration helper), `backend/app/main.py`, `backend/app/db/vector_store.py`, `backend/app/routers/settings.py`.
- **Test-Safe Pydantic Default + Startup Promotion**:
  - Keep `EmbeddingProfile.mode` Pydantic default as `"local_hash"` so isolated unit tests and bare-metal installs without `fastembed` stay deterministic and offline.
  - At application startup (`lifespan` in `main.py`), run `ensure_fastembed_default_and_migrate(repo, settings, settings_path=config.SETTINGS_FILE_PATH)`:
    1. If `app_meta` key `fastembed_default_migrated_v1` is already set, do nothing (preserves any admin's deliberate choice to stay on or revert to `local_hash`, as well as `openai_compat` installs).
    2. If `settings.embedding_profile.mode == "openai_compat"`, stamp `fastembed_default_migrated_v1 = "skipped_openai_compat"` and leave it untouched.
    3. Check whether `fastembed` is importable and `BAAI/bge-small-en-v1.5` can load cleanly (local cache or reachable). If unavailable (bare-metal without `.[embeddings]`), log a clear info/warning message and leave `local_hash` active without stamping permanent opt-out.
    4. **Fresh install** (no persisted `SETTINGS_FILE_PATH` and zero stale non-fastembed `vector_entries`, or no existing `vector_entries` to migrate): switch `settings.embedding_profile.mode = "fastembed"`, persist `cantina_settings.json`, and stamp `fastembed_default_migrated_v1 = "1"`.
    5. **Existing `local_hash` install with existing `vector_entries`**: keep `settings.embedding_profile.mode = "local_hash"` active for live searches while launching a non-blocking background task that computes `fastembed|BAAI/bge-small-en-v1.5` vectors in batches off the event loop, atomically swaps the updated `embedding_blob` + `embedding_fingerprint` rows in SQLite upon completion, switches `settings.embedding_profile.mode = "fastembed"`, persists `cantina_settings.json`, and stamps `fastembed_default_migrated_v1 = "1"`. If cancelled or failed before completion, `local_hash` remains intact with zero RAG blackout.
    6. Also check startup `stamp_unstamped_entries()` behavior: if `settings.embedding_profile.mode == "fastembed"` on a brand-new or migrated DB, legacy `NULL`-fingerprint rows from pre-`embedding_fingerprint` DBs must only be stamped `local_hash|384` if they were actually `local_hash` (do not stamp un-migrated `NULL` rows as `fastembed`).

### 3.4 Mode-Aware Remote Lore Cosine Gate
- **Target**: `backend/app/db/vector_store.py` (`_rank_candidate_rows_hybrid`).
- Replace the fixed `cosine_sim < 0.35` threshold for zero-lexical-overlap remote `location_lore` / `container_lore` with a mode-aware gate:
  - `local_hash`: `0.35` (preserving existing lexical-hash calibration and tests).
  - Dense neural embeddings (`fastembed` / `openai_compat`): `0.70` so genuine semantic synonym matches pass while unrelated sentences scoring `0.45–0.65` under BGE anisotropy do not leak into unrelated rooms.

---

## 4. Workstream 3 — Batched Per-Query Embeddings & Max-Cosine Semantic Fusion (Item #3)

- **Targets**: `backend/app/db/vector_store.py` (`search_memories`, `search_memories_for_characters`, `_rank_candidate_rows_hybrid`).
- **Separate Batched Query Embeddings**:
  - Normalize and deduplicate non-empty query strings from `queries` (falling back to `" ".join(mentioned_entities)` when `queries` is empty).
  - Embed all unique query strings in **one** batched `embed_texts(unique_queries, is_query=True)` call (respecting monkeypatched `embed_text` seams if tests override `embed_text`).
- **Max-Cosine Scoring (OR Semantics Across Orthogonal Topics)**:
  - For every candidate row whose vector matches the query dimension, compute `cosine_sim = max(float(np.dot(q_vec, doc_vec)) for q_vec in query_vecs)` (recording per-query similarity lists for MMR seeding).
  - Preserve exact single-topic Rank-1 matches rather than penalizing them via multi-list RRF summation.
- **Per-Query MMR Seeding & 1:1 Hybrid RRF**:
  - Seed the MMR candidate pool (`mmr_pool_size`, up to 16) with the top-2 hits per sub-query (deduplicated) topped up by overall `max_cosine` order, run `mmr_select(..., lambda_mult=0.7)`, and feed the resulting `embedding_ranked` list 1:1 with `keyword_ranked` into `fuse_rrf(keyword_ranked, embedding_ranked, k=60)` and `compute_dynamic_max(...)`.

---

## 5. Workstream 4 — Query-First Phase 1 Entity Ranking (Item 5b)

- **Targets**: `backend/app/engine/phase1_pre.py`, `backend/app/routers/campaign_routes/turn_streaming.py`.
- **Pure Prioritization Helper**:
  - Extract a pure, unit-testable helper `select_prioritized_known_entities(...)` (e.g., in `backend/app/engine/phase1_pre.py`) and raise the Phase 1 prompt cap from `known_entities[:30]` to `known_entities[:60]`.
- **Expanded Candidate Coverage (Secret-Safe)**:
  - Include visible active-location props (`not prop.is_hidden or prop.id in revealed_prop_ids`) and branch `episodic_chunks` keywords alongside present characters, items, active/remote location names & lore tags, world lore/Major Events, and character shard keywords.
  - **Strict Secret Guard**: Continue excluding `secret` `lore_nodes` entity tags and unrevealed hidden props at collection time so secrets never enter `known_entities` even if mentioned by the player.
- **4-Tier Ranking Order (Deduplicated Case-Insensitively)**:
  1. **Tier 1 (Query-Matched)**: Any non-secret entity matching `user_message` lexically (case-insensitive phrase match or shared non-stopword token `len >= 3`), ensuring cold Turn #15 entities referenced at Turn #400 are never truncated.
  2. **Tier 2 (Recent Context)**: Entities appearing lexically in the last 2–3 `branch_turns`.
  3. **Tier 3 (Active Scene & Major Events)**: Present characters, active location name & non-secret lore tags, present characters' equipped/inventory items, visible active-location props, and campaign Major Events (`world.lore_nodes` with `category == "history"` / campaign-scoped).
  4. **Tier 4 (Long-Tail World & Episodic Pool)**: Remaining character shard keywords, world locations, remaining world lore, remote non-secret location/container lore tags, and episodic chunk keywords.

---

## 6. Frontend / Codex Sync & Verification Scope (Phase A)

- **Admin & Codex UI**:
  - Verify `frontend/src/components/models/ModelCard.tsx` and `SettingsModal.tsx` accurately describe `Local ONNX FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dim) and surface `embedding_reindex_required` / status cleanly if an admin switches modes manually.
  - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to reflect `fastembed` semantic embeddings by default, batched multi-query max-cosine retrieval, and branch-safe shard memory indexing (while `../cybercantina-wiki` edits are planned in `PLAN.md` and deferred to merge time per `AGENTS.md`).
- **Required Checks**:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests` (offline/air-gapped safe — zero HuggingFace downloads during test runs)
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## 7. Appendix — Phase B Follow-Up Blueprint (Out of Scope for Implementation Here)

Recorded for alignment and seamless continuation in the next feature package (`TBD-verbatim-turn-recall-and-ceilings`):
1. **Item #2 — Verbatim Turn Indexing & Dynamic Elevation**:
   - Index every committed turn in Phase 5 as `source_type = 'turn_verbatim'` after stripping private whispers before embedding; re-hydrate whisper-filtered snippets dynamically from `branch_turns` (using the full campaign roster, fixing the existing `present_characters`-only gap in `elevate_compacted_episode_turns`).
   - Exclude active Zone 3 turns from `turn_verbatim` search hits, deduplicate overlapping `episodic_chunk` / `event_{turn_id}` / `turn_verbatim` hits for the same turn/span, and backfill existing campaigns in the background.
   - Map `event_{turn_id}` hits back to their `turn_id` for elevation.
   - Context-aware budget scaling (when no explicit user override is set): keep `450` tok (Rank-0 ≤55% share, ~500-char elevated snippet) on `<32k` contexts; auto-scale `recall_budget_prose_tokens` up to ~1,000–1,200 tok (Rank-0 ~1,000–1,200 chars, replacing rather than appending to chunk summary) on `≥32k` contexts; keep Phase 3 Cognition compact (~300 chars).
2. **Item #4 — OpenAI-Compat Context Ceilings**:
   - Wire probed/persisted `ProviderModelInfo.context_length` (and OpenRouter catalog length) into `resolve_actor_context_ceiling()` for overflow protection and `≥32k` detection.
   - Defer any tight `zone2_max_tokens` soft cap until Tier 2 #6 (Act/Chapter rollups) exists so Zone 2 never drops chronological history or thrashes KV caches.
