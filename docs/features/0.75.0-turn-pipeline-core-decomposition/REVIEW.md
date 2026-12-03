---
feature: turn-pipeline-core-decomposition
epic: codebase-modularization-and-budgets
github_issue: 6
target_version: 0.75.0
document_type: review
status: completed
last_updated: 2026-12-03
---

# Pre-Implementation Review — Turn Pipeline Core Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#6](https://github.com/diegolima/CyberCantina/issues/6)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Dual-Module Monkeypatching (`app.routers.campaigns` vs. `app.routers.campaign_routes.turn_streaming`)
- **Trap:** Across 80+ test call sites, some tests patch symbols ONLY on `turn_streaming` (`resolve_actor_context_ceiling` in `test_model_routing.py:558`, `assemble_four_zone_messages` in `test_empty_room_solo_turns.py:186` and `test_tracked_location_props.py:330`, `resolve_effective_models` and `resolve_rule_profiles` in `test_security_alerts_regression.py:341-357`, `get_repo` in `test_first_class_map_links.py`, `_execute_turn_stream_events` in `test_turn_streaming_cancel.py:94`), others patch ONLY on `campaigns` (`run_phase1_pre_analysis`, `get_repo`, `stream_phase4_prose`, `run_phase5_post_turn_clerk`), and some patch both. Moving turn execution into `turn_exec/` with direct `from ... import` bindings would silently bypass those monkeypatches!
- **Mitigation:** Implement `resolve_turn_attr(name, default)` in `turn_exec/types.py` checking `app.routers.campaign_routes.turn_streaming` (`val is not default`) then `app.routers.campaigns` (`val is not default`), falling back to `default`. Keep all patched symbols re-exported on `turn_streaming.py` and `campaigns.py`, invoke `_execute_turn_stream_events` via `turn_streaming`'s module global in both `stream_campaign_turn` and `submit_campaign_turn_sync`, and route every patchable lookup inside `turn_exec/` through `resolve_turn_attr(...)`.

### 2. Cross-Router & Test Direct Imports from `turn_streaming.py`
- **Trap:** `app/routers/worlds.py:51`, `chapter_routes.py:49`, `gm_routes.py:46`, `crud_and_state.py:62`, `campaigns.py:142`, and `tests/test_security_alerts_regression.py:15` import `_RELAY_ERROR_MESSAGES`, `_assert_parent_turn_finalized`, `_parse_search_slash_command`, `_Stream*`, `_Phase*`, `_execute_turn_stream_events`, and route handlers directly from `app.routers.campaign_routes.turn_streaming`.
- **Mitigation:** Re-export all of those symbols cleanly on `turn_streaming.py` (using `# noqa: F401`) so every internal and test import continues working unchanged.

### 3. SSE Yield Cadence, `choices_adjusted` Ordering, Cancellation & `asyncio.shield` in Phase 5
- **Trap:** `_execute_turn_stream_events_unlocked` emits SSE events in strict sequence (`choices_adjusted` -> `routing_decision` -> `phase1_complete` -> `Phase3ProgressEvent` packets [filtering `_p3_internal_done`] -> optional fallback `routing_decision` -> `prose_delta` packets [tracking `emitted_any_prose`] -> `turn_saved` -> `Phase5ProgressEvent` packets -> `phase5_complete`). Specifically, `choices_adjusted` (`L574`) is yielded inside setup *after* `/search` cooldown validation and *before* `/party` validation. Also Phase 3 requires `finally: p3_task.cancel()` cleanup (`L1285-1289`), and Phase 5 shields its worker (`asyncio.shield`) after `turn_saved` and restores canonical states via `repo.restore_turn_canonical_states(...)` (`L1663`) on non-cancellation errors (`test_turn_streaming_cancel.py`).
- **Mitigation:** Structure `context_setup.py`, `phase1_to_3.py`, `phase4_stream.py`, and `phase5_dispatch.py` as `AsyncIterator[dict[str, Any]]` stage generators consumed via `async for item in ...: yield item`, preserving exact yield order (including `choices_adjusted` in `prepare_turn_context`), `p3_task` cancellation cleanup, `emitted_any_prose` retry gate, `restore_turn_canonical_states`, and `asyncio.shield` around the Phase 5 worker.

### 4. `phase5_clerk` / `phase4_clerk` / `clerk.pipeline` Monkeypatch Hooks & `llm_client` Patching
- **Trap:** `tests/test_item_inventory_system.py:732` patches `app.engine.phase5_clerk.run_character_post_turn_agent`, `tests/test_narrative_routines.py:1288` patches `clerk_pipeline.extract_party_routine_from_turn` directly on `app.engine.clerk.pipeline`, `tests/test_arc_objectives_and_cognition_bridge.py:30` imports `_is_character_objective_disrupted` from `app.engine.clerk.pipeline`, and 40+ tests patch `llm_client.complete_structured` directly on the singleton `app.engine.llm_client.llm_client`.
- **Mitigation:** Keep `_resolve_character_agent_fn()` and add `_resolve_routine_extractor_fn()` (checking `app.engine.clerk.pipeline` and `app.engine.phase5_clerk`) in `clerk/context.py`, call `llm_client` via the `app.engine.llm_client.llm_client` singleton (or `phase5_clerk` lookup when replaced), and re-export `should_fast_path_passive_bystander`, `resolve_post_turn_arc_objective`, `_is_character_objective_disrupted`, `_resolve_character_agent_fn`, `_resolve_routine_extractor_fn`, and `extract_party_routine_from_turn` on `clerk/pipeline.py`.

### 5. Mutable Inter-Stage State Across Clerk Steps 0–6
- **Trap:** `run_phase5_post_turn_clerk` threads ~35 intermediate variables (`excused_departed_party_ids`, `excused_in_transit_char_ids`, `co_present_throughout_ids`, `newly_discovered_edge_ids`, `active_location`, `new_location`, `effective_elapsed_minutes`, `major_event_fired`, `auto_extract_enabled`, `gm_unlocked_spatial`, `updated_states`, etc.) across Steps 0–6. Passing 25-element tuples between functions would be brittle and unreadable.
- **Mitigation:** Encapsulate shared stage state in a typed `ClerkTurnContext` dataclass (`clerk/context.py`) and `TurnExecContext` dataclass (`turn_exec/types.py`), auditing every field initialization and mutation order carefully against the original functions.

### 6. FastAPI Route Registration, `tach.toml` & `generate_arch_docs.py`
- **Trap:** Moving `@router.post` decorators out of `turn_streaming.py` or importing routers in both files could double-register FastAPI routes or alter `CROSS_LAYER_MAP.md` handler names.
- **Mitigation:** Keep all `@router.post` decorators exclusively inside `turn_streaming.py` (delegating to `turn_exec/`). Both `app.routers.campaign_routes.turn_exec` and `app.engine.clerk.*` fall under existing `tach.toml` modules (`app.routers` and `app.engine.clerk`), and `scripts/generate_arch_docs.py` will be re-run & verified.

### 7. Budget Self-Compliance (`<= 800` / `<= 150`)
- **Trap:** Leaving any helper like `_execute_turn_stream_events_unlocked`, `retry_turn_phase5`, `run_phase5_post_turn_clerk`, `resolve_post_turn_arc_objective`, or an overly large Stage 4 module above `800 / 150 LOC` would leave stale entries in `scripts/code_budget_baseline.json` or fail `scripts/check_code_budgets.py`.
- **Mitigation:** Split Step 4 cleanly into `stage4_characters.py` (Step 4 CARE/witness/objectives/physical) and `stage4_movement_gossip.py` (Steps 4.2/4.3/4.5 movement/routines/gossip), keep every file `<= 800 LOC` and every function/method `<= 150 LOC`, verify with `--ratchet` + `--strict-ratchet`, and confirm zero `turn_streaming.py` / `turn_exec/` / `clerk/pipeline.py` / `clerk/stage*.py` / `clerk/context.py` / `clerk/objectives.py` entries remain in `code_budget_baseline.json`.
