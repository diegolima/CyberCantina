---
feature: movement-parties-gm-decomposition
epic: codebase-modularization-and-budgets
github_issue: 10
target_version: 0.79.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — Movement, Parties & GM Engine Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#10](https://github.com/diegolima/CyberCantina/issues/10)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Python Package Facade Seams & `monkeypatch` Targets
- **Trap:** Converting `movement.py`, `parties.py`, `gm_tools.py`, `gm_talk.py`, and `phase1_pre.py` into package directories moves helper execution into submodules. Several test suites patch module attributes directly:
  - `backend/tests/test_tracked_location_props.py:560` calls `monkeypatch.setattr("app.engine.phase1_pre.random.randint", lambda _a, _b: 20)`.
  - `test_model_routing.py`, `test_turn_streaming_cancel.py`, `test_turn_pipeline_decomposition.py`, `test_location_containers.py`, etc., patch `run_phase1_pre_analysis` on `campaigns` / `turn_streaming`.
  - `test_gm_tools.py`, `test_gm_talk.py`, `test_parties.py`, `test_offscreen_movement_engine.py` patch `llm_client` methods and `settings` flags (`gm_tools_enabled`, `allow_offline_fallback`).
  If `disclosures_and_dice.py` binds `from random import randint` directly instead of resolving `random` dynamically via `sys.modules["app.engine.phase1_pre"]`, `test_tracked_location_props.py:560` breaks. Similarly, if `gm_tools/loop.py` or `phase1_pre/analysis.py` bind stale references instead of checking the package facade (`sys.modules.get("app.engine.gm_tools")` / `sys.modules.get("app.engine.phase1_pre")`), patches to `gm_tools.llm_client`, `gm_tools.MAX_GM_TOOL_ROUNDS`, `gm_tools.MAX_GM_PROPOSALS_PER_TURN`, or `phase1_pre.llm_client` are silently bypassed.
- **Mitigation:**
  - Keep `import random` and `llm_client` on `app/engine/phase1_pre/__init__.py`; resolve both dynamically via `sys.modules.get("app.engine.phase1_pre")` inside `disclosures_and_dice.py` and `analysis.py`.
  - Keep `llm_client` and limit constants (`MAX_GM_TOOL_ROUNDS`, `MAX_GM_TOOL_CALLS_PER_TURN`, `MAX_GM_PROPOSALS_PER_TURN`, `GM_TOOLS_MECHANICS_ADDENDUM`, `GM_TOOLS_SYSTEM_ADDENDUM`) re-exported on `app/engine/gm_tools/__init__.py`, and resolve them dynamically in `loop.py` / `movement_proposals.py`.
  - Verify `monkeypatch.setattr("app.engine.phase1_pre.random.randint", ...)` and dynamic `gm_tools` facade limits/client resolution in `test_movement_parties_gm_phase1_decomposition.py`.

### 2. Cross-Module Private Symbol Imports (`app.engine.gm_talk` & `app.engine.phase1_pre`)
- **Trap:** Existing modules and tests import underscore-prefixed symbols directly from `app.engine.gm_talk` and `app.engine.phase1_pre`:
  - `app.engine.gm_tools` and `app.engine.gm_codex` import 10 private symbols from `app.engine.gm_talk`: `_BranchVisibility`, `_collapse_inline`, `_compute_branch_visibility`, `_container_breadcrumb`, `_estimate_tokens`, `_format_character_detail`, `_format_turn_prose_snippet`, `_is_lore_visible`, `_serialize_pinned_mention`, `_visible_location_exits_for_gm`.
  - Test suites import `_build_heuristic_llm_output` from `app.engine.phase1_pre`.
  Omitting these from `__init__.py` causes immediate `ImportError`.
- **Mitigation:**
  - Explicitly re-export all 10 private symbols in `app/engine/gm_talk/__init__.py` and `_build_heuristic_llm_output` in `app/engine/phase1_pre/__init__.py`.
  - Assert identity of all public AND cross-module private facade exports in `test_movement_parties_gm_phase1_decomposition.py`.

### 3. Bidirectional Cycle in `engine/movement/` & Hidden `<= 800 LOC` File Overruns
- **Trap:** AST call-graph analysis shows that splitting Mode 2 routine evaluation (`_evaluate_stop_departure` -> `compute_shortest_path`, `_compute_waypoints_travel_minutes` -> `compute_leg_duration_minutes`) into `routines.py` while keeping `_build_routine_plan_fields` (`-> _evaluate_stop_departure`) in `routing.py` creates an **immediate mutual import cycle** (`routines <-> routing`). Furthermore, putting `advance_movement_plan` + `advance_all_offscreen_movements` + `execute_excused_departure_step` in one `advancement.py` (`712` raw LOC), putting both `render_cognition_party_context` + `render_zone4_party_and_movement_blocks` in one `prompt_rendering.py` (`733` raw LOC), keeping `search_gm_mentions` + `_serialize_pinned_mention` in one file (`617` raw LOC), or keeping both `get_movement_plans` + `propose_movement_plan` in `movement_tools.py` (`612` raw LOC) leaves almost zero headroom below `800 LOC` once split helpers, type imports, and docstrings are added.
- **Mitigation:**
  - Structure `engine/movement/` as a strict 7-module bottom-up DAG: `routing.py` (~250 LOC, leaf helpers & Dijkstra) -> `routines.py` (~450 LOC) -> `plan_builder.py` (~480 LOC) & `routine_advancement.py` (~640 LOC) -> `advancement.py` (~440 LOC) -> `orchestration.py` (~380 LOC), plus leaf `masking.py` (~230 LOC).
  - Split `parties` prompts into `cognition_prompts.py` (~420 LOC) and `zone4_prompts.py` (~380 LOC).
  - Split `gm_talk` serialization (`serialization.py`, ~340 LOC) and mention search (`mentions.py`, ~380 LOC).
  - Split `gm_tools` movement handlers into `movement_queries.py` (~340 LOC) and `movement_proposals.py` (~370 LOC).
  - Run `scripts/check_code_budgets.py --check` at the end of **every** stage (Stages 1–5) to catch any file `> 800 LOC` or function `> 150 LOC` immediately.

### 4. Lazy Import Cycle Between `app.engine.phase1_pre` and `app.engine.choices`
- **Trap:** `backend/app/engine/choices.py:9` executes `from app.engine.phase1_pre import classify_outcome_tier` at **module import time**. Inside `phase1_pre.py`, `resolve_character_dice_checks` (`L414`) and `run_phase1_pre_analysis` (`L1366`, `L1474`) currently import `build_gate_directives`, `build_gate_check_spec`, and `resolve_choice_set` from `app.engine.choices` **lazily inside function bodies** to avoid a circular import error. Moving those imports to module top level in `disclosures_and_dice.py` or `analysis.py` triggers `ImportError: cannot import name 'classify_outcome_tier' from partially initialized module 'app.engine.phase1_pre'`!
- **Mitigation:**
  - Keep `from app.engine.choices import ...` strictly **function-local** inside `disclosures_and_dice.py` and `analysis.py`, with brief explanatory comments matching cybercantina's layer rules.
  - Add an explicit fresh-import test in `test_movement_parties_gm_phase1_decomposition.py` verifying importing `app.engine.choices` and `app.engine.phase1_pre` succeeds cleanly.

### 5. Meeting the `<= 150 LOC` Python Function Cap Across 15 Monolithic Functions
- **Trap:** `scripts/check_code_budgets.py --strict-ratchet` rejects ANY production Python function exceeding `150 LOC` once removed from `scripts/code_budget_baseline.json`. All 15 baseline functions range from `157` to `961` LOC (`execute_gm_tool` [961], `resolve_phase5_spatial_and_parties` [567], `advance_routine_movement_plan` [523], `run_phase1_pre_analysis` [421], `build_gm_context_and_messages` [385], `advance_movement_plan` [376], etc.), and sub-blocks like `propose_movement_plan` (`307 LOC`) and `get_campaign_entity` (`186 LOC`) also exceed `150 LOC`.
- **Mitigation:**
  - Decompose by logical phase / entity kind / tool action so every extracted helper and orchestrator stays `<= 120–145 LOC`.
  - Verify `0` function-budget violations after every stage via `scripts/check_code_budgets.py --check`.

### 6. Spoiler Gating, Branch Isolation, Security Hygiene & Prompt Invariants
- **Trap:** Moving masking/visibility code (`mask_movement_plan_for_player`, `mask_movement_events_for_player`, `mask_gm_movement_proposals_for_player`, `_compute_branch_visibility`, `_is_lore_visible`, `search_gm_mentions`) risks breaking `SECRET_ROUTINE_LOCATION_SENTINEL` filtering, `unlock_lore` gating, `<cognition>` stripping, linear `strip_reasoning_blocks` / `ReasoningTagStreamFilter` safety (`py/polynomial-redos`), or `sanitize_log_value` wrapping (`py/log-injection`). Splitting `parties` prompt renderers risks altering Zone 4 XML tags (`<schedule_pressure>`, `<movement_resolution>`), introducing raw CARE floats, or breaking pre-turn vs post-turn comparison (`test_clock_routines.py:1328`).
- **Mitigation:**
  - Preserve conditionals, sentinel constants, `sanitize_log_value(...)`, linear tag-scanning loops, and prompt string templates verbatim.
  - Keep `git rm` atomic when replacing each `.py` monolith with its package directory so stale `.py` files never shadow `__init__.py`.
  - Re-verify `tach check` (`backend/tach.toml` already covers all 5 package paths without edits) and regenerate `docs/architecture/` before Stage 6 completion.
