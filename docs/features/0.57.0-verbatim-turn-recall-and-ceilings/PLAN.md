---
feature: verbatim-turn-recall-and-ceilings
target_version: 0.57.0
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Phase B: Verbatim Turn Recall, Elevation Budgets & OpenAI-Compat Context Ceilings

## Step 1: Worktree & Feature Spec Package
- [x] Create isolated worktree `.worktrees/verbatim-turn-recall-and-ceilings` on branch `feat/verbatim-turn-recall-and-ceilings`
- [x] Author `FRD.md` (`docs/features/TBD-verbatim-turn-recall-and-ceilings/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-verbatim-turn-recall-and-ceilings/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-verbatim-turn-recall-and-ceilings/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Probed & Persisted `openai_compat` Context Ceilings
- [x] Update `backend/app/engine/context/lore_scope.py` (`resolve_actor_context_ceiling`):
  - Resolve `context_length` for `openai_compat` / OpenRouter / AI Horde / NanoGPT / OpenAI-compat-protocol Ollama from OpenRouter catalog -> `probe_service` cache -> persisted `ProviderRecord.cached_models` (`provider_store`).
  - Return `(context_length, max_tokens)` when known, or `(None, 0)` when unknown (never clamping to Ollama's `12288` default).
- [x] Update `backend/app/dependencies.py` & `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Pass `provider_store=get_repo().providers` into `resolve_actor_context_ceiling` and track whether the user has an explicit `recall_budget_prose_tokens` override (`has_recall_prose_override`).

## Step 3: `turn_verbatim` Indexing, Whisper-Only Scoping & `.zcc` Lifecycle
- [x] Update `backend/app/db/schema.sql` comment on `vector_entries.source_type` to document `'turn_verbatim'`.
- [x] Add a shared pure builder (`build_turn_verbatim_index_specs(...)` in `backend/app/db/turn_verbatim.py`) that:
  - Skips `__arrival__` turns.
  - Produces `turn_{turn.id}` (`character_id=None`, whisper-sanitized public user text + `raw_prose` up to 1,500 chars) for public/mixed turns, OR `turn_priv_{turn.id}` / `turn_priv_{turn.id}::{cid}` (`character_id=target_char_id`) for 100% private whisper-only turns.
- [x] Update `backend/app/engine/clerk/pipeline.py` (Phase 5 serialized vector write section) to index `turn_verbatim` on every committed turn.
- [x] Update `backend/app/services/zcc_campaign_io.py`:
  - Omit `source_type == "turn_verbatim"` rows from exported `vector_entries`, and rebuild `turn_verbatim` entries cleanly in batches on `.zcc` campaign import.

## Step 4: One-Shot Background Startup Backfill & Manual Reindex Backfill
- [x] Update `backend/app/db/vector_store.py` (`reindex`) & `backend/app/providers/seeder.py` (`ensure_turn_verbatim_backfill`):
  - Backfill missing `turn_verbatim` rows for existing campaigns in batches of 64 via `embed_texts_with_fingerprint_sync(..., is_query=False)`.
  - Guard startup backfill with `app_meta` key `turn_verbatim_backfilled_v1` and `CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL`.
- [x] Update `backend/app/main.py` (`lifespan`) to chain `ensure_turn_verbatim_backfill` cleanly after `fastembed_migration_task` (and cancel cleanly on shutdown), and set `CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL=1` in `backend/tests/conftest.py`.

## Step 5: Active Zone 3 Exclusion, Deduplication, Source Protection & GM Talk
- [x] Update `backend/app/db/vector_store.py`:
  - Include `'turn_verbatim'` in `search_memories` and `search_memories_for_characters` SQL queries.
  - Add `exclude_turn_ids` / `exclude_turn_ids_by_char` filtering for `turn_verbatim` rows.
  - Enforce strict epistemic isolation (`turn_priv_*` scoped strictly to `row["character_id"] == cid`; public `turn_*` gated by `char_witnessed_turns`).
  - Deduplicate overlapping `turn_verbatim`, `event_{turn_id}`, and `episodic_chunk` hits by `turn_id` / chunk depth span, and soft-cap episodic/turn hits to `max(2, eff_limit - 1)` when eligible lore/shard candidates exist.
- [x] Update `backend/app/engine/context/assembler.py` (`resolve_phase2_turn_context`) to pass active Zone 3 working-window turn IDs (`exclude_turn_ids`, `exclude_turn_ids_by_char`) to `VectorStore.search_memories_for_characters`.
- [x] Update `backend/app/engine/gm_talk.py` to surface `turn_verbatim` hits (deduplicated against `episodic_chunk` and pinned turn hits) as `[Turn Recap]` entries with `GmSourceRef`.

## Step 6: Upgraded Dynamic Elevation, `event_{turn_id}` Mapping & Context-Aware Recall Budgets
- [x] Update `backend/app/engine/context/zone2_episodic.py`:
  - Fix `elevate_compacted_episode_turns` whisper roster synthesis (using `character_name_map` + `present_characters`).
  - Map `event_{turn_id}` items and re-hydrate `turn_verbatim` items from `branch_turns` (strictly whisper-filtered & presence-gated), replacing verbose chunk summaries rather than appending, and supporting configurable snippet length (`160/340` `<32k`, `300/800` `≥32k`, `<=300` chars compact for cognition).
  - Add `resolve_effective_recall_prose_budget(...)` (`450` `<32k`, `900` `>=32k`, `1200` `>=64k`, respecting user/admin overrides).
  - Enforce Rank-0 `<= 55%` token budget share cap in `pack_recalled_items_to_budget(..., prefer_short_first=False)`.
- [x] Update `backend/app/engine/context/assembler.py`, `backend/app/engine/cognition/heuristics.py`, `backend/app/schemas/turn.py`, `frontend/src/types/turn.ts`, `frontend/src/components/chat/ContextHealthModal.tsx`, `frontend/src/styles/06-inspector-and-lore.css`, and `backend/app/routers/campaign_routes/turn_streaming.py` to pass `actor_ctx_ceiling`, auto-scaled `recall_budget_prose_tokens`, `turn_verbatim` type parity, and compact cognition items cleanly.

## Step 7: In-App Codex Mechanics Sync
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export` to document `turn_verbatim` indexing, `event_{turn_id}` elevation, `32k`/`64k` auto-scaled recall prose budgets, Rank-0 share protection, and probed `openai_compat` context ceilings.

## Step 8: Offline Tests & Full Verification Suite
- [x] Add `backend/tests/test_verbatim_turn_recall_and_ceilings.py` covering all Phase B behaviors.
- [x] Run full verification suite inside `.worktrees/verbatim-turn-recall-and-ceilings`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run mechanics:check && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Planned Wiki Updates (Deferred to Merge Time per `AGENTS.md`)
Record for execution in `../cybercantina-wiki` (`master`) once Phase B merges to `main`:
- **`Architecture-Context-Memory-and-State.md`**: Document `turn_verbatim` indexing (`turn_` / `turn_priv_`), Zone 3 active-window exclusion, turn/span deduplication, `event_{turn_id}` + verbatim re-hydration, Rank-0 55% share cap, and `.zcc` import rebuild.
- **`Context-Sizing-and-Performance.md`**: Document `resolve_actor_context_ceiling` support for probed/persisted `openai_compat` `context_length` and automatic `recall_budget_prose_tokens` scaling (`450` / `900` at `32k+` / `1200` at `64k+`) when un-overridden.
- **`Providers-Models-and-Embeddings.md`**: Document `turn_verbatim` automatic startup backfill / manual Reindex behavior and `openai_compat` `context_length` ceiling detection.
- **`Playing-Directing-and-Mechanics.md`**: Note Neuromancer (GM Talk) exact past turn citation via `turn_verbatim` recall.
