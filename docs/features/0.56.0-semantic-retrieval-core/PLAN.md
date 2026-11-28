---
feature: semantic-retrieval-core
target_version: 0.56.0
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Phase A: Semantic Retrieval Core

## Step 1: Worktree & Feature Spec Package
- [x] Create isolated worktree `.worktrees/semantic-retrieval-core` on branch `feat/semantic-retrieval-core`
- [x] Author `FRD.md` (`docs/features/TBD-semantic-retrieval-core/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-semantic-retrieval-core/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-semantic-retrieval-core/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Schema, Leaf Contracts & Branch-Safe Shard Supersession (5c)
- [x] Update `backend/app/schemas/character.py`:
  - Add `superseded_at_turn_ids: list[str] = Field(default_factory=list)` on `MemoryShard` and helper to merge legacy `superseded_at_turn_id` + `superseded_at_turn_ids`.
- [x] Update `backend/app/db/schema.sql` & `backend/app/db/repos/schema_init.py`:
  - Add `superseded_at_turn_ids_json TEXT NULL` to `vector_entries` and idempotent `ALTER TABLE` migration.
- [x] Update `backend/app/db/repos/characters.py`, `backend/app/db/vector_store.py`, `backend/app/db/repos/base.py`, `backend/app/db/repos/turns.py`, and `backend/app/services/zcc_campaign_io.py`:
  - Update `_is_shard_active_on_branch` and `VectorStore.search_memories*` to check merged `superseded_at_turn_id` + `superseded_at_turn_ids` against `valid_turn_ids`.
  - Update `VectorStore.upsert_entry` / `aupsert_entry` to persist `superseded_at_turn_ids_json`.
  - Update branch deletion (`turns.py`) and campaign deletion (`base.py`) to prune deleted turn IDs from `superseded_at_turn_ids_json` and `campaign_character_memories`.
  - Update `.zcc` campaign export/import (`zcc_campaign_io.py`) to filter and remap `superseded_at_turn_ids` and `superseded_at_turn_ids_json`.
- [x] Update both Clerk supersession sites:
  - `backend/app/engine/clerk/memories.py` (append `completed_turn.id` to `superseded_at_turn_ids`).
  - `backend/app/engine/clerk/pipeline.py` (40-turn compaction: append `completed_turn.id` to `superseded_at_turn_ids`).

## Step 3: Incremental Shard Embeddings & Stable Shard Vector IDs (5a)
- [x] Update `backend/app/db/repos/character_versions.py`:
  - Ensure every shard has a non-empty `shard.id` and use `f"shard_{campaign_id}_{character_id}_{shard.id}"` as `vector_entries.id`.
  - In `aupdate_campaign_character_memories`, diff incoming shards against existing `vector_entries` rows (`(title, content, keywords_json)` + `embedding_fingerprint == current_embedding_fingerprint()`) and only embed new/changed/stale shards (via batched `embed_texts`).
  - In `update_campaign_character_memories`, upsert new/changed/metadata-updated rows and delete only removed or legacy positional `_{idx}` shard rows instead of blanket `DELETE` + re-insert.
  - Fix `update_character` (`existing_shard_blobs`) to also verify `embedding_fingerprint == current_embedding_fingerprint()` when reusing cached shard blobs.

## Step 4: Batched Asymmetric `embed_texts`, Thread-Safe `fastembed`, Fingerprint-Safe Fallback & Docker Pre-Baking (#1 Core)
- [x] Update `backend/app/db/vector_math.py`:
  - Pin `FASTEMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"` and update `current_embedding_fingerprint()` to `f"fastembed|{FASTEMBED_MODEL_NAME}"`.
  - Add thread-safe `_get_fastembed_model()` with `threading.Lock` + `FASTEMBED_CACHE_PATH` support.
  - Implement `embed_texts_with_fingerprint(texts, *, is_query=False)` and `embed_texts(texts, *, is_query=False)` using `asyncio.to_thread` + `query_embed`/`passage_embed` for `fastembed`, batched `input` for Ollama `/api/embed` and OpenAI `/v1/embeddings`, and `local_hash` fallback that reports the **actual** `local_hash|{dims}` fingerprint.
  - Keep `embed_text` and `embed_text_sync` backwards-compatible and re-exported in `vector_store.py` and `repository.py`.
- [x] Update `backend/app/db/vector_store.py`:
  - Ensure `upsert_entry`, `aupsert_entry`, and `reindex` store the actual fingerprint produced by the embedding helper (preserving monkeypatched `embed_text` hooks).
- [x] Update `backend/Dockerfile`:
  - Set `ENV FASTEMBED_CACHE_PATH=/app/.fastembed_cache`, pre-download `BAAI/bge-small-en-v1.5` during build, and ensure `cantina` user ownership.

## Step 5: Startup Default & Zero-Downtime One-Shot Migration (#1 Migration)
- [x] Update `backend/app/providers/seeder.py` (or dedicated migration module) & `backend/app/main.py`:
  - Add `ensure_fastembed_default_and_migrate(repo, settings, settings_path=...)` guarded by `app_meta` key `fastembed_default_migrated_v1`.
  - Brand-new installs promote `embedding_profile.mode` to `"fastembed"` immediately if `fastembed` loads cleanly.
  - Existing `"local_hash"` installs run a non-blocking background migration that computes `fastembed|BAAI/bge-small-en-v1.5` embeddings in batches while `local_hash` stays active, swaps blobs + fingerprints atomically in SQLite, flips `settings.embedding_profile.mode = "fastembed"`, persists `cantina_settings.json`, and stamps `app_meta`.
  - Leave `"openai_compat"` installs untouched and never override an admin who later opts back into `"local_hash"`.

## Step 6: Per-Query Batched Embeddings, Max-Cosine + Sub-Query MMR Seeding & Mode-Aware Gate (#3 + #1 Calibration)
- [x] Update `backend/app/db/vector_store.py` (`search_memories`, `search_memories_for_characters`, `_rank_candidate_rows_hybrid`):
  - Deduplicate non-empty query strings and embed them in one batched call (`is_query=True`, honoring monkeypatched `embed_text` seams when overridden).
  - Score each candidate via `max_q dot(q_vec, doc_vec)` and seed `mmr_select` with top-2 hits per sub-query before 1:1 `fuse_rrf` and `compute_dynamic_max`.
  - Use mode-aware remote `location_lore` / `container_lore` cosine gate (`0.35` for `local_hash`, `0.70` for dense neural embeddings).

## Step 7: Query-First Tiered Phase 1 Entity Ranking (5b)
- [x] Update `backend/app/engine/phase1_pre.py` & `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Implement `select_prioritized_known_entities(...)` with 4-tier priority (query-matched -> last 2–3 turns -> active room/chars/items/visible props/Major Events -> remaining world/shards/episodic keywords).
  - Strictly exclude `secret` lore tags and unrevealed hidden props before prioritization.
  - Raise Phase 1 prompt slice from `known_entities[:30]` to `known_entities[:60]`.

## Step 8: Frontend Copy & In-App Codex Mechanics Sync
- [x] Check `frontend/src/components/models/ModelCard.tsx` and `SettingsModal.tsx` copy for `Local ONNX FastEmbed` (`BAAI/bge-small-en-v1.5`).
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to describe default `fastembed` semantic embeddings, multi-query max-cosine retrieval, and branch-safe shard memory indexing.

## Step 9: Automated Tests & Full Verification Suite
- [x] Add/update backend unit & integration tests (offline-safe, zero network downloads) covering:
  - Branch-safe shard supersession across sibling branches (both `memories.py` and 40-turn compaction in `pipeline.py`), branch deletion cleanup, and `.zcc` export/import round-trip.
  - Incremental shard embeddings (`aupdate_campaign_character_memories` only embeds new/changed/stale shards, removes legacy positional rows, `update_character` checks fingerprint).
  - Batched `embed_texts_with_fingerprint`, asymmetric `fastembed` query/passage routing (with mocked `TextEmbedding`), fingerprint-safe fallback (`local_hash|384` stamped when `fastembed`/`openai_compat` fails), and thread-safe init.
  - Zero-downtime startup `fastembed` default & one-shot `local_hash` -> `fastembed` migration (`openai_compat` untouched, admin opt-out preserved).
  - Multi-query max-cosine retrieval retrieving orthogonal topics cleanly without RRF averaging penalty, plus mode-aware `0.70` remote lore threshold under dense embeddings.
  - Query-first Phase 1 entity ranking surfacing cold Turn #15 entities when matched in `user_message` while excluding secrets/hidden props.
- [x] Run backend checks:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Run frontend checks:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Regenerate & verify architecture docs:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Planned Wiki Updates (Deferred to Merge Time per `AGENTS.md`)
Record for execution in `../cybercantina-wiki` (`master`) once Phase A merges to `main`:
- **`Providers-Models-and-Embeddings.md`**: Document `fastembed` (`BAAI/bge-small-en-v1.5`, 384-dim) as the default embedding engine, Docker weight pre-bundling, zero-downtime automatic migration from `local_hash`, and bare-metal fallback behavior.
- **`Architecture-Context-Memory-and-State.md`**: Document asymmetric semantic retrieval, batched multi-query max-cosine + MMR + RRF fusion, incremental branch-safe shard indexing/supersession, and query-first Phase 1 entity prioritization (`[:60]`).
- **`Installation-and-Setup.md`**: Note that Docker images pre-bundle `BAAI/bge-small-en-v1.5` weights for offline startup and document `.[embeddings]` for bare-metal Python installs.
- **`Context-Sizing-and-Performance.md`**: Note CPU ONNX embedding characteristics and O(Δ) incremental shard embedding performance.
