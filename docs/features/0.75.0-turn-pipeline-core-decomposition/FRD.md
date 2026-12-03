---
feature: turn-pipeline-core-decomposition
epic: codebase-modularization-and-budgets
github_issue: 6
target_version: 0.75.0
document_type: frd
status: completed
last_updated: 2026-12-03
---

# Feature Requirements Document (FRD)
## Turn Pipeline Core Decomposition

**Status:** Completed (`v0.75.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#6](https://github.com/diegolima/CyberCantina/issues/6)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

The two highest-churn orchestrators in CyberCantina's 5-phase turn pipeline remain massive single-function monoliths tracked as legacy exceptions in `scripts/code_budget_baseline.json`:

1. **`backend/app/routers/campaign_routes/turn_streaming.py` (`2,117 LOC`, 28 commits in the last 150 commits):**
   - `_execute_turn_stream_events_unlocked` spans **1,484 LOC** in a single async generator mixing branch/room/entity setup, `/search` and `/party` slash-command handling, situational model routing, Phase 1–4 execution, SSE streaming, initial turn persistence, and shielded Phase 5 dispatch.
   - `retry_turn_phase5` spans **263 LOC**.
2. **`backend/app/engine/clerk/pipeline.py` (`2,666 LOC`, 22 commits in the last 150 commits):**
   - `run_phase5_post_turn_clerk` spans **2,242 LOC** in a single function sharing ~35 mutable local variables across LLM dispatch, spatial location transitions, world clock & prop/secret reconciliation, inventory contention arbitration, party reconciliation, CARE witness coupling, off-screen movement & opt-in routine extraction, gossip, memory compaction, Major Events, and vector indexing.
   - `resolve_post_turn_arc_objective` spans **171 LOC**.

Every edit to either coroutine forces multi-chunk agent reads and raises silent cross-stage regression risk.

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `turn_streaming.py` into `backend/app/routers/campaign_routes/turn_exec/`:** Split setup, Phases 1–3, Phase 4 streaming & persistence, Phase 5 dispatch, and Phase 5 retry into focused stage modules (`<= 800 LOC` per file, `<= 150 LOC` per function) behind a thin `turn_streaming.py` facade preserving all SSE events, routes, and dual-module `monkeypatch` seams.
2. **Decompose `clerk/pipeline.py` into `ClerkTurnContext` + Stage Modules (`backend/app/engine/clerk/`):** Split `objectives.py`, `context.py`, and `stage0_dispatch.py` through `stage5_memories_events_indexing.py` (`<= 800 LOC` per file, `<= 150 LOC` per function) behind `clerk/pipeline.py` and `phase5_clerk.py`.
3. **Zero Baseline Footprint:** Eliminate `turn_streaming.py`, `clerk/pipeline.py`, and all 4 of their functions from `scripts/code_budget_baseline.json` via `scripts/check_code_budgets.py --ratchet`.

### Non-Goals
- Changing any turn-pipeline semantics, prompt content, SSE event shapes/order, CARE math, spatial rules, or HTTP routes.
- Refactoring `clerk/heuristics.py` (`_heuristic_spatial_and_inventory_delta`), `crud_and_state.py`, `gm_routes.py`, or any frontend component (covered in other Epic increments).

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `turn_streaming.py` Decomposition (`backend/app/routers/campaign_routes/turn_exec/`)

#### FR-1.1 Dual-Facade Monkeypatch Resolution (`turn_exec/types.py`)
- Implement `resolve_turn_attr(name: str, default: Any) -> Any`:
  - Inspect `sys.modules.get("app.routers.campaign_routes.turn_streaming")` and `sys.modules.get("app.routers.campaigns")`.
  - If `turn_streaming` exposes `name` with a value `is not default`, return it; else if `campaigns` exposes `name` with a value `is not default`, return it; else return `default`.
- All 80+ existing test patches targeting `app.routers.campaigns`, `app.routers.campaign_routes.turn_streaming`, or both—explicitly including `resolve_actor_context_ceiling`, `assemble_four_zone_messages`, `resolve_effective_models`, `resolve_rule_profiles`, `_execute_turn_stream_events`, `run_phase1_pre_analysis`, `run_phase3_multi_cognition`, `stream_phase4_prose`, `run_phase5_post_turn_clerk`, and `get_repo`—MUST continue to take effect transparently.

#### FR-1.2 `turn_exec/` Subpackage Modules
Every file `<= 800 LOC` and every Python function/method `<= 150 LOC`:
- `turn_exec/__init__.py`: subpackage exports.
- `turn_exec/types.py`: `_StreamPacketItem`, `_StreamErrorItem`, `_StreamDoneSentinel`, `_PhaseQueueItem`, `_Phase4QueueItem`, `_Phase5QueueItem`, `RELAY_ERROR_MESSAGES` (`_RELAY_ERROR_MESSAGES`), `TurnExecutionContext` dataclass, `parse_search_slash_command`, `assert_parent_turn_finalized`, `format_sse_error_event`, and `resolve_turn_attr`.
- `turn_exec/context_setup.py`: `prepare_turn_context(ctx) -> AsyncIterator[dict[str, Any]]` (split into `<= 150 LOC` helpers):
  - Campaign/world/branch/persona/settings loading, room presence & candidate entity filtering, origin location lookup, narrator auto-detection, `/search` validation & cooldown guard.
  - Runs `filter_choices_to_present(...)` and yields `{"event": "choices_adjusted", "data": {"dropped_character_ids": dropped_ids}}` strictly **after** `/search` cooldown validation and **before** `/party` action/slash validation, empty-message checks, and whisper decomposition (`turn_streaming.py:571-577`).
- `turn_exec/phase1_to_3.py`:
  - `run_phase1_and_discovery(ctx) -> AsyncIterator[dict[str, Any]]`: pre-Phase-1 situational routing, Phase 1 pre-turn analysis with fallback, `routing_decision` yield, same-turn secret/prop discovery & Crit auto-spawn evaluation, and Phase 2 scoped RAG & context resolution + `phase1_complete` yield.
  - `run_phase3_cognition(ctx) -> AsyncIterator[dict[str, Any]]`: Phase 3 per-character multi-cognition swarm yielding live `Phase3ProgressEvent` packets (filtering internal `_p3_internal_done`), supporting `ContentFilterBlockedError` fallback swap (`routing_decision`), and guaranteeing `finally: p3_task.cancel()` cleanup (`L1285-1289`).
- `turn_exec/phase4_stream.py`:
  - `_assemble_p4_messages(...)` (honoring `resolve_turn_attr`).
  - `stream_phase4_and_persist_turn(ctx) -> AsyncIterator[dict[str, Any]]`: Phase 4 SSE prose streaming tracking `prose_delta` / `emitted_any_prose`, `ContentFilterBlockedError` fallback retry guard + `routing_decision` yield, and `turn_saved` yield after `_persist_provisional_turn_node(ctx)` (participant seeding + Player-Mode masking).
- `turn_exec/phase5_dispatch.py`:
  - `run_phase5_and_shield_worker(ctx) -> AsyncIterator[dict[str, Any]]`: shielded Phase 5 post-turn clerk worker + progress queue bridge yielding live `Phase5ProgressEvent` packets and `phase5_complete`, restoring canonical states (`repo.restore_turn_canonical_states(...)`) on non-cancellation error (`L1663`), and preserving `asyncio.shield` client-disconnect SQLite safety.
  - `execute_retry_turn_phase5(...)`: decomposed `retry_turn_phase5` split into `<= 150 LOC` helpers.

#### FR-1.3 Thin `turn_streaming.py` Facade
- Retain all imports and module attributes imported by `app.routers.campaigns`, `app.routers.worlds`, `chapter_routes`, `gm_routes`, `crud_and_state`, and tests (`_RELAY_ERROR_MESSAGES`, `_parse_search_slash_command`, `_assert_parent_turn_finalized`, `_Stream*`, `_Phase*`, `assemble_four_zone_messages`, `resolve_actor_context_ceiling`, `resolve_effective_models`, `resolve_rule_profiles`, `run_phase1_pre_analysis`, `run_phase3_multi_cognition`, `stream_phase4_prose`, `run_phase5_post_turn_clerk`, `get_repo`, etc.).
- Keep the three FastAPI `@router.post` endpoints registered on `router` inside `turn_streaming.py` (`/api/campaigns/{campaign_id}/turns/stream`, `/api/campaigns/{campaign_id}/turns`, `/api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5`), plus `_execute_turn_stream_events`, `_execute_turn_stream_events_unlocked` (`<= 120 LOC`), and `stream_campaign_turn` (`<= 120 LOC`).
- Both `stream_campaign_turn` and `submit_campaign_turn_sync` MUST invoke `_execute_turn_stream_events` via `turn_streaming`'s module global (so tests patching `turn_streaming._execute_turn_stream_events` intercept both endpoints).

---

### FR-2: Pillar 2 — `clerk/pipeline.py` Decomposition (`backend/app/engine/clerk/`)

#### FR-2.1 Shared Context, Facade Seam & Objective Helpers
- `clerk/context.py`: `ClerkTurnContext` mutable dataclass holding inputs, resolved baselines, `WorldPostTurnDelta`, `char_deltas`, and inter-stage outputs (`emit_progress`, `should_fast_path_passive_bystander`, `resolve_character_agent_fn`, `resolve_routine_extractor_fn`, `resolve_summarize_chunk_structured_fn`, and `resolve_clerk_llm_client` checking `app.engine.clerk.pipeline`, `app.engine.phase5_clerk`, and `app.engine.phase4_clerk`).
- `clerk/objectives.py`: `_arc_objective_content_tokens`, `is_character_objective_disrupted`, and decomposed `resolve_post_turn_arc_objective` (every helper `<= 150 LOC`).

#### FR-2.2 Ordered Stage Modules
Every file `<= 800 LOC` and every Python function/method `<= 150 LOC`:
- `clerk/stage0_dispatch.py`: `prepare_clerk_context(ctx)` + `dispatch_clerk_and_character_agents(ctx)` (roster announcement, pre-turn baselines, candidate unrevealed secrets, `_compute_world_delta` with `telemetry_phase_scope("phase5_clerk", "World Clerk")` & sanitized static `phase4_agent_error`, `_invoke_char_agent` / `_run_single_char_agent`, rolling episodic compression check, narrator fast-path, and parallel vs. sequential dispatch).
- `clerk/stage1_spatial.py`: `resolve_spatial_transition(ctx)` — Step 1 active location transition (`stay`, `move_existing`, `connect_existing`, `improvise_new` + improvised locations/edges/containers).
- `clerk/stage2_clock_reveals_props.py`: `resolve_clock_reveals_and_props(ctx)` — Step 2 world clock advancement, first-visit arrival tracking & scene flag merging, Step 2.5 prose-grounded secret reveals, Step 2.6 room prop claim validation & arbitration.
- `clerk/stage3_inventory_parties.py`: `arbitrate_inventory_and_reconcile_parties(ctx)` — Step 3 permanent custody protection + two-tier inventory contention detection & Clerk arbitration, Step 3.5 deterministic party & spatial reconciliation (`resolve_phase5_spatial_and_parties`, excused departures).
- `clerk/stage4_characters.py`: `reconcile_character_states_with_care(ctx)` — Step 4 per-character CARE + witness coupling + arc objectives + physical state snapshot reconciliation.
- `clerk/stage4_movement_gossip.py`: `advance_movements_routines_and_gossip(ctx)` — Step 4.2 deterministic off-screen multi-turn movement (`advance_all_offscreen_movements`), Step 4.3 opt-in Clerk routine extraction for newly formed/converted NPC parties (via `resolve_routine_extractor_fn()`), and Step 4.5 prose-verified gossip & player direct revelations.
- `clerk/stage5_memories_events_indexing.py`: `persist_and_index_turn_post_clerk(ctx)` — Step 5 per-character memories (ephemeral extraction + dedup + 40-turn compaction), Step 5.5 Major Event persistence (Codex lore or spatial override), Step 6 sequential vector embedding/indexing & final `repo.update_turn_post_clerk(...)`.

#### FR-2.3 Thin `clerk/pipeline.py` Coordinator & Re-Exports
- Slim `clerk/pipeline.py` (`<= 200 LOC`, every function `<= 150 LOC`) keeping `run_phase5_post_turn_clerk` with its exact keyword signature & return type `(TurnNodeRecord, list[EpisodicChunkRecord])`, chaining Stage 0 -> Stage 1 -> Stage 2 -> Stage 3 -> Stage 4 (`stage4_characters` -> `stage4_movement_gossip`) -> Stage 5, and re-exporting `should_fast_path_passive_bystander`, `resolve_post_turn_arc_objective`, `_is_character_objective_disrupted`, `_resolve_character_agent_fn`, `_resolve_routine_extractor_fn`, and `extract_party_routine_from_turn` for `clerk/__init__.py`, `phase5_clerk.py`, and existing tests.

---

### FR-3: Baseline Ratchet, Layering & Architecture Docs
- Run `scripts/check_code_budgets.py --ratchet` and verify `scripts/code_budget_baseline.json` contains **zero** entries for `turn_streaming.py`, `turn_exec/`, `clerk/pipeline.py`, `clerk/context.py`, `clerk/objectives.py`, or `clerk/stage*.py`, and `--strict-ratchet` exits `0`.
- Regenerate `docs/architecture/` via `scripts/generate_arch_docs.py` and verify `--check`, `tach check`, and `ruff check`.

---

## 4. Verification & Acceptance Criteria

1. **New Decomposition Tests (`backend/tests/test_turn_pipeline_decomposition.py`):**
   - Verifies `resolve_turn_attr` precedence when patching `turn_streaming` only, `campaigns` only, both, or neither (covering `resolve_effective_models` and `get_repo`).
   - Verifies `_resolve_routine_extractor_fn` honors `monkeypatch.setattr(clerk_pipeline, "extract_party_routine_from_turn", ...)`.
   - Verifies `prepare_turn_context` yields `choices_adjusted` strictly before `/party` validation.
   - Verifies facade re-export parity across `turn_streaming`, `campaigns`, `clerk.pipeline`, and `phase5_clerk`.
   - Verifies `_parse_search_slash_command`, `_is_character_objective_disrupted`, and `resolve_post_turn_arc_objective` invariants.
2. **Full Repo Verification Suite:**
   - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
   - `cd backend && .venv/bin/tach check`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `--strict-ratchet`
   - `backend/.venv/bin/pytest backend/tests`
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
