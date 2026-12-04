---
feature: movement-parties-gm-decomposition
epic: codebase-modularization-and-budgets
github_issue: 10
target_version: 0.79.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## Movement, Parties & GM Engine Decomposition

**Status:** Completed (`0.79.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#10](https://github.com/diegolima/CyberCantina/issues/10)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Five interconnected backend engine modules in `backend/app/engine/` exceed both the `<= 800 LOC` file budget and the `<= 150 LOC` Python function budget (`9,958` combined LOC, **15** oversized functions tracked in `scripts/code_budget_baseline.json`):

1. **`backend/app/engine/movement.py` (`2,726 LOC`; 5 functions > 150 LOC):**
   - Mixes Mode 2 clock-routine schedule evaluation (`evaluate_routine_schedule_state` [`227 LOC`]), shortest-path Dijkstra routing & multi-waypoint plan construction (`_build_routed_plan_fields` [`157 LOC`]), Mode 2 routine advancement (`advance_routine_movement_plan` [`523 LOC`]), ad-hoc/direct movement stepping (`advance_movement_plan` [`376 LOC`]), global off-screen tick orchestration (`advance_all_offscreen_movements` [`200 LOC`]), and player spoiler masking (`mask_movement_plan_for_player`, `mask_movement_events_for_player`).
2. **`backend/app/engine/parties.py` (`2,571 LOC`; 4 functions > 150 LOC):**
   - Combines party membership queries & lifecycle CRUD (`apply_party_leave`, `apply_party_kick`, `apply_party_disband`, `apply_party_invite_acceptances`, `create_npc_only_party`), strict co-location reconciliation (`reconcile_parties_strict_colocation`), monolithic Phase 5 spatial/party arbitration (`resolve_phase5_spatial_and_parties` [`567 LOC`]), manual override movement (`resolve_location_override_movement` [`225 LOC`]), `/party` slash command parsing/validation, and cognition/Zone 4 prompt renderers (`render_cognition_party_context` [`265 LOC`], `render_zone4_party_and_movement_blocks` [`304 LOC`]).
3. **`backend/app/engine/gm_tools.py` (`1,676 LOC`; 1 function > 150 LOC):**
   - Bundles GM tool JSON definitions and system addenda (`GM_TOOL_DEFINITIONS`, `GM_TOOLS_SYSTEM_ADDENDUM`, `GM_TOOLS_MECHANICS_ADDENDUM`), status formatting, unmasked world/leaf loading & movement proposal masking, a single `961 LOC` `execute_gm_tool` dispatcher across all 9 GM tools (`search_world_codex`, `get_world_codex_entry`, `search_campaign_turns`, `get_campaign_turns`, `get_campaign_entity`, `propose_world_lore_entry`, `lookup_game_rules`, `get_movement_plans`, `propose_movement_plan`), and `run_gm_tool_loop`.
4. **`backend/app/engine/gm_talk.py` (`1,500 LOC`; 2 functions > 150 LOC):**
   - Mixes linear reasoning-block stripping & streaming filter (`strip_reasoning_blocks`, `ReasoningTagStreamFilter`), active-branch visibility & spoiler gating (`_compute_branch_visibility`, `_visible_location_exits_for_gm`, `_is_lore_visible`), unified `@` mention search (`search_gm_mentions` [`295 LOC`]), pinned mention/detail serializers (`_serialize_pinned_mention` [`135 LOC`]), and full GM prompt/history assembly (`build_gm_context_and_messages` [`385 LOC`]).
5. **`backend/app/engine/phase1_pre.py` (`1,485 LOC`; 3 functions > 150 LOC):**
   - Combines token/fuzzy persona disclosure matching, native d20 check resolution (`resolve_character_dice_checks` [`199 LOC`]), speaker ordering, regex-based heuristic fallback (`_build_heuristic_llm_output` [`225 LOC`]), prioritized entity selection, and async LLM pre-turn orchestration (`run_phase1_pre_analysis` [`421 LOC`]).

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `backend/app/engine/movement.py` into `backend/app/engine/movement/`** (`__init__.py <= 120 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
2. **Decompose `backend/app/engine/parties.py` into `backend/app/engine/parties/`** (`__init__.py <= 120 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
3. **Decompose `backend/app/engine/gm_talk.py` into `backend/app/engine/gm_talk/`** (`__init__.py <= 100 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
4. **Decompose `backend/app/engine/gm_tools.py` into `backend/app/engine/gm_tools/`** (`__init__.py <= 100 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
5. **Decompose `backend/app/engine/phase1_pre.py` into `backend/app/engine/phase1_pre/`** (`__init__.py <= 100 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
6. **Baseline Removal, Verification & Architecture Sync:** Remove all 5 file entries and all 15 function entries from `scripts/code_budget_baseline.json` via `--ratchet`, add decomposition parity & `monkeypatch` contract tests in `backend/tests/test_movement_parties_gm_phase1_decomposition.py`, regenerate `docs/architecture/`, and pass all backend and frontend checks.

### Non-Goals
- Changing any movement stepping arithmetic, Mode 2 routine schedule semantics, spoiler-masking logic, party co-location rules, prompt text/section tags, d20 outcome tiers/DC gates, GM tool schemas, or REST/SSE contracts.
- Rewriting caller imports across routers, wizards, `clerk/`, `context/`, `cognition/`, `gm_codex.py`, `routine_extractor.py`, or existing tests.
- Modifying unrelated grandfathered baseline files (`backend/app/db/repos/*`, `backend/app/schemas/*`, frontend files) or editing `docs/epics/codebase-modularization-and-budgets.md` inside the feature branch before merge time.

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `backend/app/engine/movement.py` -> `backend/app/engine/movement/`
Strict 7-module acyclic bottom-up DAG + thin `__init__.py` facade (every `.py` file `<= 800 LOC`, targeting `<= 650 LOC`, every function `<= 150 LOC`, targeting `<= 120 LOC`):
1. `backend/app/engine/movement/routing.py` (~250 LOC; leaf): Constants (`MIN_EFFECTIVE_LEG_MINUTES`, `MAX_TICK_STEPS`, `UPCOMING_ROUTINE_WINDOW_MINUTES`, `parse_routine_world_timestamp`), `is_world_clock_parseable`, `_MovementUnit`, `_collapse_consecutive_targets`, `_override_matches`, `is_edge_traversable`, `compute_leg_duration_minutes`, `compute_edge_routing_weight`, `_select_best_traversable_edge`, `compute_non_secret_reachable_location_ids`, `compute_shortest_path`, `_dedupe_link_overrides`.
2. `backend/app/engine/movement/routines.py` (~450 LOC; depends only on `routing.py`): `RoutineCueState`, `_sort_dedup_routine_entries`, `_entry_time`, `_find_earliest_occurrence_strictly_after`, `_next_occurrence_after`, `_resolve_anchor_occurrence`, `_compute_waypoints_travel_minutes`, `_evaluate_stop_departure`, `_roll_to_active_routine_occurrence`, and modular helpers composing `evaluate_routine_schedule_state` (`<= 120 LOC` per function).
3. `backend/app/engine/movement/plan_builder.py` (~480 LOC; depends on `routing.py` + `routines.py`): Modular helpers composing `_build_routed_plan_fields`, `_build_routine_plan_fields`, `build_movement_plan`, and `reroute_movement_plan_after_relocation`.
4. `backend/app/engine/movement/routine_advancement.py` (~640 LOC; depends on `routing.py` + `routines.py`): `_compute_cycle_duration_without_player`, `_routine_cycle_touches_player`, and modular helpers (hold/sync, catch-up stepping, active leg arrival) composing `advance_routine_movement_plan`.
5. `backend/app/engine/movement/advancement.py` (~440 LOC; depends on `routing.py` + `routines.py` + `routine_advancement.py`): Modular helpers composing `advance_movement_plan`.
6. `backend/app/engine/movement/orchestration.py` (~380 LOC; depends on `routing.py`, `routines.py`, `plan_builder.py`, `routine_advancement.py`, `advancement.py`): `execute_excused_departure_step`, `get_in_transit_character_ids`, and modular helpers composing `advance_all_offscreen_movements`.
7. `backend/app/engine/movement/masking.py` (~230 LOC): `_is_leg_undiscovered_secret`, `mask_movement_plan_for_player`, `mask_movement_events_for_player`, `format_recent_arrivals_cue`.
8. `backend/app/engine/movement/__init__.py` (`<= 120 LOC`): Thin re-export facade exposing all 18+ public symbols (`MAX_TICK_STEPS`, `MIN_EFFECTIVE_LEG_MINUTES`, `UPCOMING_ROUTINE_WINDOW_MINUTES`, `RoutineCueState`, `advance_all_offscreen_movements`, `advance_movement_plan`, `advance_routine_movement_plan`, `build_movement_plan`, `compute_non_secret_reachable_location_ids`, `compute_shortest_path`, `evaluate_routine_schedule_state`, `execute_excused_departure_step`, `format_recent_arrivals_cue`, `get_in_transit_character_ids`, `is_world_clock_parseable`, `mask_movement_events_for_player`, `mask_movement_plan_for_player`, `parse_routine_world_timestamp`, `reroute_movement_plan_after_relocation`).

### FR-2: Pillar 2 — `backend/app/engine/parties.py` -> `backend/app/engine/parties/`
Strict acyclic 6-module layout + `__init__.py` (every `.py` file `<= 800 LOC`, targeting `<= 650 LOC`, every function `<= 150 LOC`):
1. `backend/app/engine/parties/lifecycle.py` (~580 LOC): `EXCUSED_DEPARTURE_MIN_LATE_MINUTES` re-export, basic party lookups & election helpers (`find_member_party`, `get_player_party`, `get_npc_only_parties`, `get_co_located_player_party_npcs`, `default_party_name`, `elect_party_leader`, `is_unit_eligible_for_excused_departure`, `_is_character_excuse_suppressed_by_turn`, `resolve_character_travel_intent_enum`, `_pause_plan_in_player_party`), `reconcile_parties_strict_colocation`, and lifecycle CRUD (`apply_party_leave`, `apply_party_kick`, `apply_party_disband`, `apply_party_invite_acceptances`, `create_npc_only_party`).
2. `backend/app/engine/parties/commands.py` (~280 LOC): `/party` slash command parser & validation (`is_party_slash_command`, `_match_at_target_prefix`, `_extract_chained_at_targets`, `parse_party_slash_command`, `validate_party_action`, `synthesize_party_action_message`).
3. `backend/app/engine/parties/reconciliation.py` (~600 LOC): `_delta_location_transition` and modular Phase 5 helpers composing `resolve_phase5_spatial_and_parties` (narrator mode step, player/follower movement step, excused departure & solo/NPC steps, invite/action/split arbitration).
4. `backend/app/engine/parties/overrides.py` (~320 LOC): Modular helpers composing `resolve_location_override_movement` and `resolve_character_location_override`.
5. `backend/app/engine/parties/cognition_prompts.py` (~420 LOC): Zero-float helpers (`_describe_care_edge_qualitative`, `build_party_invite_roll_directives`, `_format_routine_schedule_cue_line`) and modular section helpers composing `render_cognition_party_context`.
6. `backend/app/engine/parties/zone4_prompts.py` (~380 LOC): Modular section helpers composing `render_zone4_party_and_movement_blocks` (preserving zero Zone 1 leakage and conditional `<movement_resolution>` rendering, reusing `_format_routine_schedule_cue_line` from `cognition_prompts.py`).
7. `backend/app/engine/parties/__init__.py` (`<= 120 LOC`): Thin compatibility facade re-exporting all 22 public symbols cleanly.

### FR-3: Pillar 3 — `backend/app/engine/gm_talk.py` -> `backend/app/engine/gm_talk/`
Strict acyclic 4-module layout + `__init__.py` (every `.py` file `<= 800 LOC`, targeting `<= 650 LOC`, every function `<= 150 LOC`):
1. `backend/app/engine/gm_talk/filtering_and_visibility.py` (~310 LOC): `logger`, `_REASONING_TAGS`, `_estimate_tokens`, `_collapse_inline`, linear `strip_reasoning_blocks`, `ReasoningTagStreamFilter`, `_BranchVisibility`, `_container_ancestors`, `_container_breadcrumb`, `_compute_branch_visibility`, `_visible_location_exits_for_gm`, `_is_lore_visible`, `_collect_permitted_lore`, `_lore_badge`.
2. `backend/app/engine/gm_talk/serialization.py` (~340 LOC): `_format_turn_prose_snippet`, `_safe_gm_loc_label`, `_format_movement_plan_summary`, `_format_character_detail`, `_format_gm_location_props_block`, and `_serialize_pinned_mention`.
3. `backend/app/engine/gm_talk/mentions.py` (~380 LOC): `_parse_turn_number_query`, category candidate collectors (`characters`, `lore`, `locations`, `containers`, `turns`, `game_mechanics`) composing `search_gm_mentions` (`<= 120 LOC`).
4. `backend/app/engine/gm_talk/context_builder.py` (~520 LOC): `GmPreparedContext`, carryover/fallback helpers (`_has_recent_mechanic_carryover`, `_resolve_non_tool_mechanics_blocks`, `apply_non_tool_mechanics_fallback`), modular retrieval/default-context/history trimming helpers composing `build_gm_context_and_messages` (`<= 120 LOC`), `build_offline_gm_reply`, `is_offline_fallback_enabled`.
5. `backend/app/engine/gm_talk/__init__.py` (`<= 100 LOC`): Re-exports all 8 public symbols AND all 10 private symbols imported by `app.engine.gm_tools` and `app.engine.gm_codex` (`_BranchVisibility`, `_collapse_inline`, `_compute_branch_visibility`, `_container_breadcrumb`, `_estimate_tokens`, `_format_character_detail`, `_format_turn_prose_snippet`, `_is_lore_visible`, `_serialize_pinned_mention`, `_visible_location_exits_for_gm`).

### FR-4: Pillar 4 — `backend/app/engine/gm_tools.py` -> `backend/app/engine/gm_tools/`
Strict acyclic 5-module layout + `__init__.py` (every `.py` file `<= 800 LOC`, targeting `<= 650 LOC`, every function `<= 150 LOC`):
1. `backend/app/engine/gm_tools/definitions.py` (~280 LOC): `LlmToolCall` re-export, constants (`MAX_GM_TOOL_ROUNDS`, `MAX_GM_TOOL_CALLS_PER_TURN`, `MAX_GM_PROPOSALS_PER_TURN`), `GM_TOOLS_SYSTEM_ADDENDUM`, `GM_TOOLS_MECHANICS_ADDENDUM`, `GM_MECHANICS_TOOL_DEFINITION`, `GM_TOOL_DEFINITIONS`, `describe_gm_tool_status`, `_dedupe_sources`.
2. `backend/app/engine/gm_tools/world_and_turns.py` (~450 LOC): `_is_base_world_node` plus focused per-tool handlers (`search_world_codex`, `get_world_codex_entry`, `search_campaign_turns`, `get_campaign_turns`, per-kind helpers & `get_campaign_entity`, `propose_world_lore_entry`, `lookup_game_rules`).
3. `backend/app/engine/gm_tools/movement_queries.py` (~340 LOC): `_load_unmasked_world_and_leaf`, `_plan_has_secret_stops`, `mask_gm_movement_proposals_for_player`, `_format_live_routine_state`, `_tool_get_movement_plans`.
4. `backend/app/engine/gm_tools/movement_proposals.py` (~370 LOC): `_resolve_loc_token` plus split `_tool_propose_movement_plan` helpers (action validation, routed proposal builder, Mode 2 routine proposal builder).
5. `backend/app/engine/gm_tools/loop.py` (~230 LOC): Dispatch-table-backed `execute_gm_tool` (`<= 80 LOC`), `_build_synthesis_messages`, and `run_gm_tool_loop` (resolving `llm_client` and limit constants dynamically via `sys.modules.get("app.engine.gm_tools")` when overridden by callers/tests).
6. `backend/app/engine/gm_tools/__init__.py` (`<= 100 LOC`): Re-exports all 10+ symbols (`GM_MECHANICS_TOOL_DEFINITION`, `GM_TOOL_DEFINITIONS`, `GM_TOOLS_SYSTEM_ADDENDUM`, `GM_TOOLS_MECHANICS_ADDENDUM`, `LlmToolCall`, `MAX_GM_PROPOSALS_PER_TURN`, `MAX_GM_TOOL_CALLS_PER_TURN`, `MAX_GM_TOOL_ROUNDS`, `describe_gm_tool_status`, `execute_gm_tool`, `mask_gm_movement_proposals_for_player`, `run_gm_tool_loop`, plus `llm_client`).

### FR-5: Pillar 5 — `backend/app/engine/phase1_pre.py` -> `backend/app/engine/phase1_pre/`
Every `.py` file `<= 800 LOC` (targeting `<= 650 LOC`) and every function/method `<= 150 LOC`:
1. `backend/app/engine/phase1_pre/disclosures_and_dice.py` (~530 LOC): `detect_persona_disclosures_token_matching`, `detect_persona_disclosures`, `classify_outcome_tier`, `build_tier_directives`, `resolve_dice_check` (resolving `random` dynamically via `sys.modules.get("app.engine.phase1_pre")` so `monkeypatch.setattr("app.engine.phase1_pre.random.randint", ...)` works reliably), `_PLAYER_SOCIAL_CONTEST_RE`, `_infer_fallback_check_role`, `_normalize_party_invite_rolls`, and modular gate/auto roll helpers composing `resolve_character_dice_checks` (**preserving** the function-local lazy import `from app.engine.choices import build_gate_directives`).
2. `backend/app/engine/phase1_pre/heuristics.py` (~410 LOC): `_RISKY_ACTION_PATTERNS`, `_HOSTILE_WORDS`, `_VULNERABLE_WORDS`, `_SARCASTIC_WORDS`, `select_speaker_order`, focused heuristic extraction helpers composing `_build_heuristic_llm_output` (`<= 120 LOC`), and `heuristic_pre_turn_analysis`.
3. `backend/app/engine/phase1_pre/analysis.py` (~520 LOC): `PHASE1_KNOWN_ENTITIES_LIMIT`, `_ENTITY_MATCH_STOPWORDS`, `_ENTITY_TOKEN_RE`, `_entity_matches_signal`, `select_prioritized_known_entities`, and modular prompt-build / LLM-call (dynamic `llm_client` lookup) / post-normalization helpers composing `run_phase1_pre_analysis` (**preserving** function-local lazy imports `from app.engine.choices import build_gate_check_spec, resolve_choice_set`).
4. `backend/app/engine/phase1_pre/__init__.py` (`<= 100 LOC`): Keeps `import random` and `llm_client` on the facade namespace and re-exports all 9 public symbols + `_build_heuristic_llm_output` + `PHASE1_KNOWN_ENTITIES_LIMIT`.

### FR-6: Decomposition Tests, Baseline Ratchet & Architecture Docs
1. Add `backend/tests/test_movement_parties_gm_phase1_decomposition.py` verifying:
   - All exported symbols (including all 10 private exports on `gm_talk`, `_build_heuristic_llm_output` + `random` on `phase1_pre`, and `GM_TOOLS_MECHANICS_ADDENDUM` / limits on `gm_tools`) match the original contracts.
   - `monkeypatch.setattr("app.engine.phase1_pre.random.randint", ...)` determinism on `resolve_dice_check` / `resolve_character_dice_checks`, plus `gm_tools` dynamic limit/client seam behavior.
   - Core behavior parity checks for `movement`, `parties`, `gm_talk`, `gm_tools`, and `phase1_pre`.
2. Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify none of the 5 modules or 15 functions remain in `scripts/code_budget_baseline.json`.
3. Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`) and verify all checks (`--check`, `--strict-ratchet`, `tach check`, `ruff`, `pytest`, frontend checks).

---

## 4. Acceptance Criteria

1. All 5 `__init__.py` facades are `<= 120 LOC`, every file in `movement/`, `parties/`, `gm_tools/`, `gm_talk/`, `phase1_pre/` is `<= 800 LOC` (targeting `<= 650 LOC`), and every Python function/method is `<= 150 LOC`.
2. `scripts/code_budget_baseline.json` contains zero entries for any of the 5 engine modules or 15 legacy functions, and `scripts/check_code_budgets.py --strict-ratchet` exits `0`.
3. Every existing public and cross-module private import and every test `monkeypatch` target resolves identically without rewriting existing callers or `backend/tach.toml`.
4. Full verification passes in `.worktrees/movement-parties-gm-decomposition`:
   - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
