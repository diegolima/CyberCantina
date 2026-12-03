---
feature: turn-pipeline-core-decomposition
epic: codebase-modularization-and-budgets
github_issue: 6
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-03
---

# Implementation Plan — Turn Pipeline Core Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#6](https://github.com/diegolima/CyberCantina/issues/6)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/turn-pipeline-core-decomposition` (`feat/turn-pipeline-core-decomposition`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `backend/app/engine/clerk/pipeline.py` into `ClerkTurnContext` & Stage Modules
- [x] Create `backend/app/engine/clerk/context.py` (`<= 800 LOC`, every function `<= 150 LOC`):
  - `ClerkTurnContext` dataclass encapsulating inputs, pre-turn baselines, `WorldPostTurnDelta`, `char_deltas`, spatial/clock/reveal/prop/inventory/party/CARE/movement/memory/event/indexing outputs, `emit_progress(...)`, `should_fast_path_passive_bystander`, `_resolve_character_agent_fn` (`phase5_clerk` / `phase4_clerk` lookup), and `_resolve_routine_extractor_fn` (`clerk.pipeline` / `phase5_clerk` lookup for `extract_party_routine_from_turn`)
- [x] Create `backend/app/engine/clerk/objectives.py` (`<= 800 LOC`, every function `<= 150 LOC`):
  - `_arc_objective_content_tokens`, `_is_character_objective_disrupted`, and decomposed `resolve_post_turn_arc_objective`
- [x] Extract ordered Clerk stage modules (every file `<= 800 LOC`, every function `<= 150 LOC`):
  - `backend/app/engine/clerk/stage0_dispatch.py`: roster announcement, pre-turn baselines, unrevealed secret candidates, `_compute_world_delta`, `_invoke_char_agent`/`_run_single_char_agent`, compression threshold check, narrator fast-path, sequential/parallel dispatch (`run_stage0_llm_dispatch(ctx)`)
  - `backend/app/engine/clerk/stage1_spatial.py`: active location transition (`stay`, `move_existing`, `connect_existing`, `improvise_new` + improvised locations/edges/containers + visited tracking)
  - `backend/app/engine/clerk/stage2_clock_reveals_props.py`: world clock advancement, scene flag merging, prose-grounded secret reveals, and room prop claim validation/arbitration
  - `backend/app/engine/clerk/stage3_inventory_parties.py`: permanent custody protection, two-tier inventory contention detection & Clerk arbitration, deterministic party & spatial reconciliation (`resolve_phase5_spatial_and_parties`, excused departures)
  - `backend/app/engine/clerk/stage4_characters.py`: Step 4 per-character CARE + witness coupling + arc objectives + physical state snapshot reconciliation
  - `backend/app/engine/clerk/stage4_movement_gossip.py`: Step 4.2 off-screen multi-turn movement (`advance_all_offscreen_movements`), Step 4.3 opt-in Clerk routine extraction (via `_resolve_routine_extractor_fn()`), and Step 4.5 prose-verified gossip & player revelations
  - `backend/app/engine/clerk/stage5_memories_events_indexing.py`: per-character personal memories & 40-turn compaction, Major Event persistence, sequential vector embedding/indexing, and `repo.update_turn_post_clerk(...)`
- [x] Slim `backend/app/engine/clerk/pipeline.py` (`<= 200 LOC`, every function `<= 150 LOC`) to `run_phase5_post_turn_clerk` coordinator + re-exports (`should_fast_path_passive_bystander`, `resolve_post_turn_arc_objective`, `_is_character_objective_disrupted`, `_resolve_character_agent_fn`, `_resolve_routine_extractor_fn`, `extract_party_routine_from_turn`)
- [x] Verify Stage 1:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests/test_narrative_routines.py backend/tests/test_item_inventory_system.py backend/tests/test_arc_objectives_and_cognition_bridge.py backend/tests -q`

## Stage 2: Decompose `backend/app/routers/campaign_routes/turn_streaming.py` into `turn_exec/`
- [x] Create `backend/app/routers/campaign_routes/turn_exec/` package (every file `<= 800 LOC`, every function `<= 150 LOC`):
  - `turn_exec/__init__.py`
  - `turn_exec/types.py`: `_StreamPacketItem`, `_StreamErrorItem`, `_StreamDoneSentinel`, `_PhaseQueueItem`, `_Phase4QueueItem`, `_Phase5QueueItem`, `_RELAY_ERROR_MESSAGES`, `TurnExecContext`, `_parse_search_slash_command`, `_assert_parent_turn_finalized`, and dual-module `resolve_turn_attr`
  - `turn_exec/context_setup.py`: `prepare_turn_context(ctx)` (`AsyncIterator`) — campaign/world/branch/persona/settings loading, room presence & entity candidate filtering, origin location lookup, narrator auto-detection, `/search` cooldown guard, `filter_choices_to_present` yielding `choices_adjusted` strictly before `/party` validation, whisper decomposition, and pre-Phase-1 situational routing
  - `turn_exec/phase1_to_3.py`: Phase 1 pre-turn analysis & fallback + choice validation + post-Phase-1 routing (`routing_decision`), Phase 2 context resolution (`phase1_complete`), and Phase 3 multi-cognition swarm + queue bridge (filtering `_p3_internal_done`, `finally: p3_task.cancel()` cleanup)
  - `turn_exec/phase4_stream.py`: `_assemble_p4_messages` (via `resolve_turn_attr`), Phase 4 SSE `prose_delta` streaming (`emitted_any_prose` fallback retry gate), and initial turn persistence + participant seeding + Player-Mode masking (`turn_saved`)
  - `turn_exec/phase5_dispatch.py`: shielded Phase 5 post-turn clerk worker + progress queue bridge (`phase5_complete`, `restore_turn_canonical_states` error recovery, `asyncio.shield`), plus decomposed `execute_retry_turn_phase5(...)`
- [x] Slim `backend/app/routers/campaign_routes/turn_streaming.py` (`<= 280 LOC`, every function `<= 150 LOC`) to a thin router/facade preserving all route decorators, cross-router imports (`_RELAY_ERROR_MESSAGES`, `_assert_parent_turn_finalized`, etc.), test `monkeypatch` re-exports (`resolve_effective_models`, `get_repo`, etc.), and invoking `_execute_turn_stream_events` via `turn_streaming`'s module global in both `stream_campaign_turn` and `submit_campaign_turn_sync`
- [x] Verify Stage 2:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests/test_model_routing.py backend/tests/test_turn_streaming_cancel.py backend/tests/test_audit_batch1_epistemic_atomicity.py backend/tests/test_security_alerts_regression.py backend/tests/test_narrator_meta_actor.py -q`

## Stage 3: Regression Tests, Baseline Ratchet, Architecture Docs & Full Verification
- [x] Add `backend/tests/test_turn_pipeline_decomposition.py` covering `resolve_turn_attr` precedence (`turn_streaming`, `campaigns`, both, default), `_resolve_routine_extractor_fn` monkeypatch resolution, `prepare_turn_context` `choices_adjusted` ordering before `/party` validation, facade re-export parity, and decomposed helper invariants
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify `turn_streaming.py` and `clerk/pipeline.py` (files and all 4 functions) are completely removed from `scripts/code_budget_baseline.json`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/turn-pipeline-core-decomposition`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
  - `cd backend && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal backend turn-pipeline modularization with zero user-facing behavior, UI, or API changes.
