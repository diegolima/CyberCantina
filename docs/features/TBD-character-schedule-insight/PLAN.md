---
feature: character-schedule-insight
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-07
---

# Implementation Plan — Character Schedule Insight

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-schedule-insight` (`feat/character-schedule-insight`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [ ] Obtain explicit user approval before editing production code

---

## Stage 1: Phase 1 Schema, Prompt, Fallback Heuristic & Frontend Type Parity
- [ ] Update `backend/app/schemas/turn/pre_turn.py`:
  - Add `touches_schedule: bool = Field(default=False, ...)` to `PreTurnLLMOutput`
  - Append `"touches_schedule"` to `_PRE_TURN_LLM_REQUIRED_KEYS` (inherited by `PreTurnWithRoutingLLMOutput`)
- [ ] Update `backend/app/prompts/defaults.py`:
  - Document `- touches_schedule (bool)` concisely in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (preserving all prompt-governance counts and existing `"low trust"` / `"PreTurnAnalysis"` assertions)
- [ ] Update `backend/app/engine/phase1_pre/heuristics.py`:
  - Add linear O(n) `detect_schedule_query_heuristic(user_message: str) -> bool` (no polynomial regex quantifiers)
  - Populate `touches_schedule=detect_schedule_query_heuristic(user_message)` inside `_build_heuristic_llm_output` (so both `heuristic_pre_turn_analysis` and `_invoke_phase1_llm_or_heuristic` fallback in `analysis.py` inherit it cleanly)
- [ ] Update `frontend/src/types/mechanics.ts`:
  - Add `touches_schedule?: boolean;` to `PreTurnAnalysis`
- [ ] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_prompt_governance.py tests/test_audit_batch2_care_cognition.py`

---

## Stage 2: Core `schedule_insight.py` Formatter, Redaction, Compression & Bridge (`<= 450 LOC`)
*(Enforce `backend/tach.toml`: `app.engine.parties` imports strictly from `app.engine.movement` and `app.schemas`—never `app.engine.world_clock`, `app.engine.mentions`, or `app.engine.phase1_pre`. Enforce acyclic intra-package DAG: `lifecycle.py` ← `schedule_insight.py` ← `cognition_prompts.py` & `zone4_prompts.py`.)*
- [ ] Create `backend/app/engine/parties/schedule_insight.py` (`<= 450 LOC`, every function `<= 150 LOC`):
  - Centralized spoiler redaction (`non_secret_reachable_location_ids` + `SECRET_ROUTINE_LOCATION_SENTINEL` -> time + `"private/undisclosed business"`, `label` stripped, `status_reason` sanitized to `"Route currently blocked"` when hidden/unreachable)
  - 3-layer extraction & edge states:
    - `route_stops` (active from `target_index`, suppressing completed non-looping `status == "arrived"` / `target_index >= len(route_stops)` routes, handling `loop=True`, `in_transit=True`, and custom non-Gregorian clocks)
    - `appointments` (chronological relative date labels, `arrived_at` active lingering, overdue `(sched_dt, miss_dt]`, and skipping stale expired `> miss_dt` or already-completed entries)
    - `routine_entries` (pure stdlib 7-day lookback using `parse_routine_hhmm` + `parse_routine_world_timestamp` for current active slot when at stop, today's remaining stops, and condensed weekday-grouped patterns)
  - Runtime state labeling (`blocked`, `paused_in_player_party` -> `Paused while traveling with <Player>`, `paused_in_npc_party`)
  - **Tier 1 formatter** (`render_cognition_schedule_awareness`, compact mode: 1–2 lines, 0 tokens when no applicable plan; active Group for NPC party, paused personal routine + appointments for player-party companions, personal schedule without `"party"` terminology for solo NPCs)
  - **Tier 2 formatter** (expanded bounded snapshot: max 4 route stops, 4 appointments, 6 today routine stops, 4 condensed weekday lines + `(+N more)` overflow indicators + natural in-genre speech framing)
  - **Cognition -> Zone 4 Bridge** (`cognition_references_schedule` evaluating effective plan(s) with high-precision schedule cues and non-secret `label`/destination matching strictly excluding `active_location_id` and secret stops; zero polynomial regex quantifiers)
  - **Zone 4 Renderer** (`render_zone4_schedule_context_block`) scoped strictly to relevant characters (invited targets, addressed/active speakers on `touches_schedule`, or Cognition-triggered characters), excluding `departing_solo_ids` / `departing_party_ids` when `not pre_turn.touches_schedule`, deduplicating shared NPC-party Group schedules when 2+ members are selected, and including explicit epistemic privacy & Cognition-first agency directives

---

## Stage 3: Phase 3 Cognition & Zone 4 Prose Integration
*(Keep `zone4_ephemeral.py` at `<= 908 LOC` and `build_zone4_ephemeral_tail_frame` at `<= 698 LOC` per `scripts/code_budget_baseline.json`.)*
- [ ] Update `backend/app/engine/cognition/runner.py` (`line 510`):
  - Pass `world_timestamp=eff_world_time or None` to `render_cognition_party_context(...)` so callers omitting `world_timestamp` preserve the `world.global_rules.starting_timestamp` fallback
- [ ] Update `backend/app/engine/parties/cognition_prompts.py` (`<= 680 LOC`):
  - Integrate `render_cognition_schedule_awareness(...)` into `render_cognition_party_context(...)` (Tier 1 always-on when applicable plan exists; Tier 2 when `pre_turn.touches_schedule` or `party_action.kind == "invite"`), rendered inside `<schedule_awareness>` separate from `<routine_schedule>`
- [ ] Update `backend/app/engine/parties/zone4_prompts.py` (`<= 500 LOC`):
  - Add optional `is_narrator: bool = False`, `is_solo: bool = False`, `user_message: str | None = None`, `addressed_character_ids: set[str] | None = None` to `render_zone4_party_and_movement_blocks(...)`
  - Append `<character_schedule_context>` from `render_zone4_schedule_context_block(...)` when non-empty (skipped on Narrator/Solo turns; respects `departing_party_ids` / `departing_solo_ids` when `not pre_turn.touches_schedule`)
- [ ] Update `backend/app/engine/context/zone4_ephemeral.py` (`<= 908 LOC`, `build_zone4_ephemeral_tail_frame <= 698 LOC`):
  - Compute `addressed_character_ids` inline with zero new imports (`{w.character_id for w in decomposed_message.whispers if w.target_scope.value == "local"} if decomposed_message and decomposed_message.whispers else None`) and pass `is_narrator`, `is_solo`, `user_message`, `addressed_character_ids` into `render_zone4_party_and_movement_blocks(...)`, compacting multiline expressions around `eff_parties` / `z4_states` / `eff_cognitions` for net `<= 0` LOC delta
- [ ] Update `backend/app/engine/parties/__init__.py` exports if needed
- [ ] Verify Stage 3 immediately: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_clock_routines.py tests/test_narrative_routines.py tests/test_character_appointments.py` and `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 4: In-App Codex Sync & Test Suite
- [ ] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` topic) to document passive character schedule awareness across Cognition and Prose, natural in-world expression, and secret-location privacy
- [ ] Run `npm --prefix frontend run mechanics:export` to regenerate `backend/app/reference/game_mechanics_catalog.json`
- [ ] Add `backend/tests/test_character_schedule_insight.py` covering:
  - Phase 1 `touches_schedule` in `PreTurnLLMOutput` / `PreTurnWithRoutingLLMOutput` JSON Schema `required` + `detect_schedule_query_heuristic` via `_build_heuristic_llm_output` & `heuristic_pre_turn_analysis`
  - All 4 membership/plan combinations: solo NPC (zero `"party"` language), player-party companion (`Paused while traveling with <Player>` + personal appointments), NPC-party member (Tier 1 active Group vs. Tier 2 Group + paused personal schedule), and no-plan 0-token guarantee
  - Edge states: current routine stop when at room, completed one-shot route (`status="arrived"`), `in_transit=True`, custom-calendar Mode 1 fallback, `arrived_at` lingering appointment, overdue `(sched_dt, miss_dt]` appointment, stale `> miss_dt` appointment skipped, and blocked `status_reason` masking
  - Tier 2 bounded caps on 48-entry routines / 24 appointments / 64 route stops, weekday compression, and natural-language framing
  - Triggering paths: `touches_schedule=True`, `party_action.kind="invite"`, and Cognition -> Zone 4 bridge (`cognition_references_schedule`, verifying current-room-name non-triggering, secret-stop non-matching, and non-triggering on broad words like `"meet"` / `"busy"`)
  - Zone 4 scoping: skips Narrator/Solo turns, omits idle bystanders, respects `departing_solo_ids` / `departing_party_ids` when `not pre_turn.touches_schedule`, deduplicates shared NPC-party Group schedules when 2+ members are included, and includes epistemic & Cognition-first deception directive
  - Strict spoiler redaction (`SECRET_ROUTINE_LOCATION_SENTINEL` and outside `non_secret_reachable_location_ids` -> time + `private/undisclosed business`, `label` stripped, `status_reason` masked)
  - `cognition/runner.py` `eff_world_time` fallback when `world_timestamp=None`

---

## Stage 5: Full Verification & Merge-Time Wiki Plan
- [ ] Run full verification inside `.worktrees/character-schedule-insight/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

### Planned Sibling Wiki Updates (Apply at Merge Time in `../cybercantina-wiki`)
- **`Playing-Directing-and-Mechanics.md`:** Note that characters passively know their active routes, upcoming appointments, and daily/weekly routines during thought and dialogue, referencing them naturally while keeping secret destinations undisclosed and respecting personal privacy/deception.
- **`Live-Inspector-Map-and-Timeline.md`:** Clarify in the Schedules/Routines/Appointments overview that configured routes, routines, and appointments now inform in-character replies even outside the 30-minute departure-pressure window.
- **`Architecture-Turn-Pipeline.md` & `Architecture-Context-Memory-and-State.md`:** Document `touches_schedule` in Phase 1, two-tier `<schedule_awareness>` / `<character_schedule_context>` disclosure in Phase 3 & Zone 4, Cognition-to-Zone-4 schedule bridging, and `reachable_loc_ids` redaction.
