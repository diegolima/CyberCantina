---
feature: movement-parties-gm-decomposition
epic: codebase-modularization-and-budgets
github_issue: 10
target_version: 0.79.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Movement, Parties & GM Engine Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#10](https://github.com/diegolima/CyberCantina/issues/10)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/movement-parties-gm-decomposition` (`feat/movement-parties-gm-decomposition`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `backend/app/engine/movement.py` (`2,726 LOC`, 5 oversized functions) -> `backend/app/engine/movement/`
- [x] Create strict acyclic 7-module DAG + facade under `backend/app/engine/movement/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`):
  1. `routing.py` (~250 LOC; leaf): `MIN_EFFECTIVE_LEG_MINUTES`, `MAX_TICK_STEPS`, `UPCOMING_ROUTINE_WINDOW_MINUTES`, `parse_routine_world_timestamp`, `is_world_clock_parseable`, `_MovementUnit`, `_collapse_consecutive_targets`, `_override_matches`, `is_edge_traversable`, `compute_leg_duration_minutes`, `compute_edge_routing_weight`, `_select_best_traversable_edge`, `compute_non_secret_reachable_location_ids`, `compute_shortest_path`, `_dedupe_link_overrides`
  2. `routines.py` (~450 LOC; imports only `routing.py`): `RoutineCueState`, schedule deduplication/anchor/stop/roll helpers, and modular helpers composing `evaluate_routine_schedule_state` (`<= 120 LOC` per function)
  3. `plan_builder.py` (~480 LOC; imports `routing.py` + `routines.py`): modular helpers composing `_build_routed_plan_fields`, `_build_routine_plan_fields`, `build_movement_plan`, `reroute_movement_plan_after_relocation`
  4. `routine_advancement.py` (~640 LOC; imports `routing.py` + `routines.py`): `_compute_cycle_duration_without_player`, `_routine_cycle_touches_player`, and modular Mode 2 helpers (hold/sync, catch-up tick stepping, active leg arrival) composing `advance_routine_movement_plan`
  5. `advancement.py` (~440 LOC; imports `routing.py` + `routines.py` + `routine_advancement.py`): modular helpers composing `advance_movement_plan` (`<= 120 LOC` each)
  6. `orchestration.py` (~380 LOC; imports `routing.py`, `routines.py`, `plan_builder.py`, `routine_advancement.py`, `advancement.py`): `execute_excused_departure_step`, `get_in_transit_character_ids`, and modular helpers composing `advance_all_offscreen_movements`
  7. `masking.py` (~230 LOC): `_is_leg_undiscovered_secret`, `mask_movement_plan_for_player`, `mask_movement_events_for_player`, `format_recent_arrivals_cue`
  8. `__init__.py` (`<= 120 LOC`): Thin re-export facade preserving all 18+ public symbols (including `UPCOMING_ROUTINE_WINDOW_MINUTES`, `MAX_TICK_STEPS`, `MIN_EFFECTIVE_LEG_MINUTES`, `parse_routine_world_timestamp`, `RoutineCueState`); remove `backend/app/engine/movement.py`
- [x] Verify Stage 1:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_offscreen_movement_engine.py tests/test_clock_routines.py tests/test_narrative_routines.py tests/test_first_class_map_links.py tests/test_runtime_spatial_improvisation.py -q`

## Stage 2: Decompose `backend/app/engine/parties.py` (`2,571 LOC`, 4 oversized functions) -> `backend/app/engine/parties/`
- [x] Create acyclic 6-module package + facade under `backend/app/engine/parties/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`):
  1. `lifecycle.py` (~580 LOC): `EXCUSED_DEPARTURE_MIN_LATE_MINUTES` re-export, basic party lookups & election helpers, excused-departure & travel-intent resolvers, `_pause_plan_in_player_party`, `reconcile_parties_strict_colocation`, and party CRUD (`apply_party_leave`, `apply_party_kick`, `apply_party_disband`, `apply_party_invite_acceptances`, `create_npc_only_party`)
  2. `commands.py` (~280 LOC): `is_party_slash_command`, `_match_at_target_prefix`, `_extract_chained_at_targets`, `parse_party_slash_command`, `validate_party_action`, `synthesize_party_action_message`
  3. `reconciliation.py` (~600 LOC): `_delta_location_transition` and modular Phase 5 helpers composing `resolve_phase5_spatial_and_parties` (preserving narrator isolation, pre-turn vs post-turn comparison for multi-turn legs, excused departure rules, and party split/invite resolution, every function `<= 140 LOC`)
  4. `overrides.py` (~320 LOC): Modular helpers composing `resolve_location_override_movement` (`<= 130 LOC`) and `resolve_character_location_override`
  5. `cognition_prompts.py` (~420 LOC): `_describe_care_edge_qualitative`, `build_party_invite_roll_directives`, `_format_routine_schedule_cue_line`, plus modular section helpers composing `render_cognition_party_context` (`<= 130 LOC`, zero raw CARE floats)
  6. `zone4_prompts.py` (~380 LOC): Modular section helpers composing `render_zone4_party_and_movement_blocks` (`<= 130 LOC`, zero Zone 1 leakage, conditional `<movement_resolution>`, imports `_format_routine_schedule_cue_line` from `cognition_prompts.py`)
  7. `__init__.py` (`<= 120 LOC`): Thin re-export facade preserving all 22 public symbols; remove `backend/app/engine/parties.py`
- [x] Verify Stage 2:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_parties.py tests/test_starting_locations_and_parties.py tests/test_clock_routines.py tests/test_narrative_routines.py tests/test_empty_room_solo_turns.py -q`

## Stage 3: Decompose `backend/app/engine/gm_talk.py` (`1,500 LOC`, 2 oversized functions) -> `backend/app/engine/gm_talk/`
- [x] Create acyclic 4-module package + facade under `backend/app/engine/gm_talk/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`):
  1. `filtering_and_visibility.py` (~310 LOC): `logger`, `_REASONING_TAGS`, `_estimate_tokens`, `_collapse_inline`, linear `strip_reasoning_blocks`, `ReasoningTagStreamFilter`, `_BranchVisibility`, `_container_ancestors`, `_container_breadcrumb`, `_compute_branch_visibility`, `_visible_location_exits_for_gm`, `_is_lore_visible`, `_collect_permitted_lore`, `_lore_badge`
  2. `serialization.py` (~340 LOC): `_format_turn_prose_snippet`, `_safe_gm_loc_label`, `_format_movement_plan_summary`, `_format_character_detail`, `_format_gm_location_props_block`, `_serialize_pinned_mention`
  3. `mentions.py` (~380 LOC): `_parse_turn_number_query`, category candidate collectors (`characters`, `lore`, `locations`, `containers`, `turns`, `game_mechanics`) composing `search_gm_mentions` (`<= 120 LOC`)
  4. `context_builder.py` (~520 LOC): `GmPreparedContext`, `_has_recent_mechanic_carryover`, `_resolve_non_tool_mechanics_blocks`, `apply_non_tool_mechanics_fallback`, modular retrieval/default-context/history trimming helpers composing `build_gm_context_and_messages` (`<= 120 LOC`), `build_offline_gm_reply`, `is_offline_fallback_enabled`
  5. `__init__.py` (`<= 100 LOC`): Thin re-export facade preserving all 8 public exports AND all 10 cross-module private exports required by `gm_tools` and `gm_codex`; remove `backend/app/engine/gm_talk.py`
- [x] Verify Stage 3:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_gm_talk.py tests/test_gm_mechanics.py tests/test_gm_tools.py -q`

## Stage 4: Decompose `backend/app/engine/gm_tools.py` (`1,676 LOC`, 1 `961-LOC` dispatcher) -> `backend/app/engine/gm_tools/`
- [x] Create acyclic 5-module package + facade under `backend/app/engine/gm_tools/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`):
  1. `definitions.py` (~280 LOC): `LlmToolCall`, constants (`MAX_GM_TOOL_ROUNDS`, `MAX_GM_TOOL_CALLS_PER_TURN`, `MAX_GM_PROPOSALS_PER_TURN`), `GM_TOOLS_SYSTEM_ADDENDUM`, `GM_TOOLS_MECHANICS_ADDENDUM`, `GM_MECHANICS_TOOL_DEFINITION`, `GM_TOOL_DEFINITIONS`, `describe_gm_tool_status`, `_dedupe_sources`
  2. `world_and_turns.py` (~450 LOC): `_is_base_world_node` plus focused per-tool handlers (`search_world_codex`, `get_world_codex_entry`, `search_campaign_turns`, `get_campaign_turns`, `get_campaign_entity` + per-kind entity serialization helpers, `propose_world_lore_entry`, `lookup_game_rules`), each `<= 120 LOC`
  3. `movement_queries.py` (~340 LOC): `_load_unmasked_world_and_leaf`, `_plan_has_secret_stops`, `mask_gm_movement_proposals_for_player`, `_format_live_routine_state`, `_tool_get_movement_plans`
  4. `movement_proposals.py` (~370 LOC): `_resolve_loc_token` and split `_tool_propose_movement_plan` helpers (`_build_routed_movement_proposal`, `_build_routine_movement_proposal`, action validation), each `<= 130 LOC`, resolving `MAX_GM_PROPOSALS_PER_TURN` dynamically via facade when overridden
  5. `loop.py` (~230 LOC): Table/dispatch-backed `execute_gm_tool` (`<= 80 LOC`), `_build_synthesis_messages`, and `run_gm_tool_loop` (`<= 130 LOC`, resolving `llm_client` and limit constants dynamically via `sys.modules.get("app.engine.gm_tools")`)
  6. `__init__.py` (`<= 100 LOC`): Thin re-export facade preserving `llm_client`, `GM_TOOLS_SYSTEM_ADDENDUM`, `GM_TOOLS_MECHANICS_ADDENDUM`, `MAX_GM_TOOL_CALLS_PER_TURN`, and all 9 imported public exports; remove `backend/app/engine/gm_tools.py`
- [x] Verify Stage 4:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_gm_tools.py tests/test_gm_talk.py tests/test_gm_mechanics.py tests/test_narrative_routines.py -q`

## Stage 5: Decompose `backend/app/engine/phase1_pre.py` (`1,485 LOC`, 3 oversized functions) -> `backend/app/engine/phase1_pre/`
- [x] Create acyclic 3-module package + facade under `backend/app/engine/phase1_pre/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`):
  1. `disclosures_and_dice.py` (~530 LOC): Keyword/disclosure matchers (`detect_persona_disclosures_token_matching`, `detect_persona_disclosures`), `classify_outcome_tier`, `build_tier_directives`, `resolve_dice_check` (resolving `random` dynamically via `sys.modules.get("app.engine.phase1_pre")` so `monkeypatch.setattr("app.engine.phase1_pre.random.randint", ...)` works reliably), `_PLAYER_SOCIAL_CONTEST_RE`, `_infer_fallback_check_role`, `_normalize_party_invite_rolls`, and modular gate/auto roll helpers composing `resolve_character_dice_checks` (**keeping `from app.engine.choices import build_gate_directives` lazy inside the function body** to preserve the `app.engine.choices` import boundary)
  2. `heuristics.py` (~410 LOC): `_RISKY_ACTION_PATTERNS`, `_HOSTILE_WORDS`, `_VULNERABLE_WORDS`, `_SARCASTIC_WORDS`, `select_speaker_order`, focused heuristic extraction helpers composing `_build_heuristic_llm_output` (`<= 120 LOC`), `heuristic_pre_turn_analysis`
  3. `analysis.py` (~520 LOC): `PHASE1_KNOWN_ENTITIES_LIMIT`, `_ENTITY_MATCH_STOPWORDS`, `_ENTITY_TOKEN_RE`, `_entity_matches_signal`, `select_prioritized_known_entities`, and modular prompt-context / dynamic `llm_client` dispatch / post-normalization helpers composing `run_phase1_pre_analysis` (**keeping `from app.engine.choices import build_gate_check_spec, resolve_choice_set` lazy inside the function body**)
  4. `__init__.py` (`<= 100 LOC`): Retains `import random` and `llm_client` on the facade namespace and re-exports all 9 public symbols + `_build_heuristic_llm_output` + `PHASE1_KNOWN_ENTITIES_LIMIT`; remove `backend/app/engine/phase1_pre.py`
- [x] Verify Stage 5:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_dice_rolls_and_reactions.py tests/test_tracked_location_props.py tests/test_character_choices.py tests/test_character_mentions_and_whispers.py tests/test_user_personas.py tests/test_parties.py tests/test_model_routing.py tests/test_physical_stance.py tests/test_turn_pipeline_decomposition.py -q`

## Stage 6: Decomposition Tests, Baseline Ratchet, Architecture Docs & Full Verification
- [x] Add `backend/tests/test_movement_parties_gm_phase1_decomposition.py`:
  - Assert facade re-export parity across all 5 packages (including all 10 private exports on `app.engine.gm_talk`, `_build_heuristic_llm_output` + `random` on `app.engine.phase1_pre`, `GM_TOOLS_MECHANICS_ADDENDUM` on `app.engine.gm_tools`, and `UPCOMING_ROUTINE_WINDOW_MINUTES` on `app.engine.movement`)
  - Verify `monkeypatch.setattr("app.engine.phase1_pre.random.randint", ...)` drives `resolve_dice_check` / `resolve_character_dice_checks`, verify dynamic `sys.modules` resolution in `gm_tools`, and verify importing `app.engine.choices` alongside `app.engine.phase1_pre` succeeds cleanly without circular import errors
  - Smoke/parity unit tests for pure `movement` routing/routine/masking helpers, `parties` slash commands/co-location/cognition & Zone 4 rendering, `gm_talk` linear reasoning filter & branch visibility, `gm_tools` tool dispatch & proposal masking, and `phase1_pre` heuristic fallback
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all 5 files and 15 Python functions are completely removed from `scripts/code_budget_baseline.json`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/movement-parties-gm-decomposition`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal backend modularization with zero user-facing UI, command, mechanic, or workflow changes.
