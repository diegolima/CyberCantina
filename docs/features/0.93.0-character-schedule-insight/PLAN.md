---
feature: character-schedule-insight
target_version: 0.93.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Character Schedule Insight

**Status:** Completed (`v0.93.0`)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-schedule-insight` (`feat/character-schedule-insight`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Phase 1 Schema, Prompt, Fallback Heuristic & Frontend Type Parity
- [x] Update `backend/app/schemas/turn/pre_turn.py`:
  - Add `touches_schedule: bool = Field(default=False, ...)` to `PreTurnLLMOutput`
  - Append `"touches_schedule"` to `_PRE_TURN_LLM_REQUIRED_KEYS` (inherited by `PreTurnWithRoutingLLMOutput`)
- [x] Update `backend/app/prompts/defaults.py`:
  - Document `- touches_schedule (bool)` concisely in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (preserving all prompt-governance counts and existing `"low trust"` / `"PreTurnAnalysis"` assertions)
- [x] Update `backend/app/engine/phase1_pre/heuristics.py`:
  - Add linear O(n) `detect_schedule_query_heuristic(user_message: str) -> bool` (no polynomial regex quantifiers)
  - Populate `touches_schedule=detect_schedule_query_heuristic(user_message)` inside `_build_heuristic_llm_output` (so both `heuristic_pre_turn_analysis` and `_invoke_phase1_llm_or_heuristic` fallback in `analysis.py` inherit it cleanly)
- [x] Update `frontend/src/types/mechanics.ts`:
  - Add `touches_schedule?: boolean;` to `PreTurnAnalysis`
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_prompt_governance.py tests/test_audit_batch2_care_cognition.py`

---

## Stage 2: Core `schedule_insight.py` Formatter, Redaction, Compression & Bridge
*(Enforce `backend/tach.toml`: `app.engine.parties` imports strictly from `app.engine.movement` and `app.schemas`—never `app.engine.world_clock`, `app.engine.mentions`, or `app.engine.phase1_pre`. Enforce acyclic intra-package DAG: `lifecycle.py` ← `schedule_insight.py` ← `cognition_prompts.py` & `zone4_prompts.py`.)*
- [x] Create `backend/app/engine/parties/schedule_insight.py` (`<= 800 LOC`, every function `<= 150 LOC`):
  - Centralized spoiler redaction (`non_secret_reachable_location_ids` + `SECRET_ROUTINE_LOCATION_SENTINEL` -> time + `"private/undisclosed business"`, `label` stripped, `status_reason` sanitized to `"Route currently blocked"` when hidden/unreachable)
  - 3-layer extraction & edge states:
    - `route_stops` (active from `target_index`, suppressing completed non-looping `status == "arrived"` / `target_index >= len(route_stops)` routes, handling `loop=True`, `in_transit=True`, and custom non-Gregorian clocks)
    - `appointments` (chronological relative date labels, `arrived_at` active lingering, overdue `(sched_dt, miss_dt]`, and skipping stale expired `> miss_dt` or already-completed entries)
    - `routine_entries` (pure stdlib 7-day lookback using `parse_routine_hhmm` + `parse_routine_world_timestamp` for current active unpaused slot when at stop, today's remaining stops, and condensed weekday-grouped patterns)
  - Runtime state labeling (`blocked`, `paused_in_player_party` -> `Paused while traveling with <Player>`, `paused_in_npc_party`), with `html.escape(..., quote=False)` on dynamic headings and paused notes
  - **Tier 1 formatter** (`render_cognition_schedule_awareness`, compact mode: 1–2 lines, 0 tokens when no applicable plan; active Group for NPC party, paused personal routine + appointments for player-party companions, personal schedule without `"party"` terminology for solo NPCs)
  - **Tier 2 formatter** (expanded bounded snapshot: max 4 route stops, 4 appointments, 6 today routine stops, 4 condensed weekday lines + `(+N more)` overflow indicators + natural in-genre speech framing)
  - **Cognition -> Zone 4 Bridge** (`cognition_references_schedule` evaluating effective plan(s) with high-precision schedule cues and word-bounded non-secret `label`/destination matching strictly excluding `active_location_id`, completed one-shot routes, and secret stops; zero polynomial regex quantifiers)
  - **Zone 4 Renderer** (`render_zone4_schedule_context_block`) scoped strictly to relevant characters (invited targets, addressed/active speakers on `touches_schedule` capped at 2 present fallback speakers, or Cognition-triggered characters), excluding `departing_solo_ids` / `departing_party_ids` when `not pre_turn.touches_schedule`, deduplicating shared NPC-party Group schedules when 2+ members are selected, and including explicit epistemic privacy & Cognition-first agency directives

---

## Stage 3: Phase 3 Cognition & Zone 4 Prose Integration
*(Keep `zone4_ephemeral.py` at `<= 908 LOC` and `build_zone4_ephemeral_tail_frame` at `<= 698 LOC` per `scripts/code_budget_baseline.json`.)*
- [x] Update `backend/app/engine/cognition/runner.py` (`line 510`):
  - Pass `world_timestamp=eff_world_time or None` to `render_cognition_party_context(...)` so callers omitting `world_timestamp` preserve the `world.global_rules.starting_timestamp` fallback
- [x] Update `backend/app/engine/parties/cognition_prompts.py` (`<= 680 LOC`):
  - Integrate `render_cognition_schedule_awareness(...)` into `render_cognition_party_context(...)` (Tier 1 always-on when applicable plan exists; Tier 2 when `pre_turn.touches_schedule` or `character_id` is an invited target of `party_action.kind == "invite"`), rendered inside `<schedule_awareness>` separate from `<routine_schedule>`
- [x] Update `backend/app/engine/parties/zone4_prompts.py` (`<= 500 LOC`):
  - Add optional `is_narrator: bool = False`, `is_solo: bool = False`, `user_message: str | None = None`, `addressed_character_ids: set[str] | None = None` to `render_zone4_party_and_movement_blocks(...)`, extracting `_render_zone4_schedule_pressure_block` to stay within the `150 LOC` function cap
  - Append `<character_schedule_context>` from `render_zone4_schedule_context_block(...)` when non-empty (skipped on Narrator/Solo turns; respects `departing_party_ids` / `departing_solo_ids` when `not pre_turn.touches_schedule`)
- [x] Update `backend/app/engine/context/zone4_ephemeral.py` (`<= 908 LOC`, `build_zone4_ephemeral_tail_frame <= 698 LOC`):
  - Compute `addressed_character_ids` inline with zero new imports (`{w.character_id for w in decomposed_message.whispers if w.target_scope.value == "local"} if decomposed_message and decomposed_message.whispers else None`) and pass `is_narrator`, `is_solo`, `user_message`, `addressed_character_ids` into `render_zone4_party_and_movement_blocks(...)`, compacting multiline expressions around `eff_parties` / `z4_states` / `eff_cognitions` for net `<= 0` LOC delta
- [x] Update `backend/app/engine/parties/__init__.py` exports cleanly
- [x] Verify Stage 3 immediately: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_clock_routines.py tests/test_narrative_routines.py tests/test_character_appointments.py` and `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 4: In-App Codex Sync & Test Suite
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` topic) to document passive character schedule awareness across Cognition and Prose, natural in-world expression, and secret-location privacy
- [x] Run `npm --prefix frontend run mechanics:export` to regenerate `backend/app/reference/game_mechanics_catalog.json`
- [x] Add `backend/tests/test_character_schedule_insight.py` covering Phase 1 schema & live-LLM precedence vs. heuristic fallback, all 4 membership/plan combinations, 0-token no-plan guarantee, edge states, bounded caps on 48/24/64 plans, weekday compression, invite scoping, word-bounded Cognition -> Zone 4 bridge, remote-whisper exclusion, 2-speaker unaddressed cap, XML escaping, excused-departure non-interference, shared NPC-party deduplication, strict secret redaction, and `cognition/runner.py` `eff_world_time` fallback

---

## Stage 5: Full Verification & Merge-Time Wiki Sync
- [x] Run full verification inside `.worktrees/character-schedule-insight/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest -n auto tests` (`932` passed)
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test` (`105` test files, `688` tests passed)
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Apply & commit sibling wiki updates in `../cybercantina-wiki`:
  - `Playing-Directing-and-Mechanics.md`
  - `Live-Inspector-Map-and-Timeline.md`
  - `Architecture-Turn-Pipeline.md`
  - `Architecture-Context-Memory-and-State.md`
