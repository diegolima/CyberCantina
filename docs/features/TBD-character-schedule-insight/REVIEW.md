---
feature: character-schedule-insight
target_version: TBD
document_type: review
status: draft
last_updated: 2026-12-07
---

# Pre-Implementation Review — Character Schedule Insight

**Status:** Draft (`TBD`, updated after pre-implementation adversarial audit)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) & [Character & Party Appointments](../0.91.0-character-appointments/FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Zero-Headroom Code Budget on `zone4_ephemeral.py` (`scripts/code_budget_baseline.json`)
- **Trap:** `scripts/code_budget_baseline.json` enforces strict ceilings on `zone4_ephemeral.py`:
  - `backend/app/engine/context/zone4_ephemeral.py`: **908 / 908 LOC** (0 lines of headroom)
  - `backend/app/engine/context/zone4_ephemeral.py::build_zone4_ephemeral_tail_frame`: **698 / 698 LOC** (0 lines of headroom)
  - `backend/app/engine/parties/cognition_prompts.py`: **626 / 800 LOC**
  - `backend/app/engine/parties/zone4_prompts.py`: **436 / 800 LOC**
  Adding multi-line parameters to `render_zone4_party_and_movement_blocks(...)` inside `build_zone4_ephemeral_tail_frame` without offsetting lines fails `scripts/check_code_budgets.py --check`.
- **Mitigation:**
  - Isolate all schedule formatting, weekday compression, redaction, relevance filtering, and Cognition-reference detection inside **`backend/app/engine/parties/schedule_insight.py`** (`<= 450 LOC`, every function `<= 150 LOC`).
  - Keep `cognition_prompts.py` (`<= 680 LOC`) and `zone4_prompts.py` (`<= 500 LOC`) well under the `800 LOC` cap.
  - In `zone4_ephemeral.py`, extract local whisper target IDs inline with zero new imports (`{w.character_id for w in decomposed_message.whispers if w.target_scope.value == "local"}` when `decomposed_message` is present), and compact the existing multiline expressions around lines 733–737 (`eff_parties`) and 755–764 (`z4_states`, `eff_cognitions`) so `build_zone4_ephemeral_tail_frame` stays **`<= 698 LOC`** and `zone4_ephemeral.py` stays **`<= 908 LOC`** (verified via `scripts/check_code_budgets.py --check` at Stage 3 and Stage 5).

---

### 2. `tach.toml` Architecture Boundary & Intra-Package Acyclic Import DAG
- **Trap:** `backend/tach.toml` restricts `app.engine.parties` to `depends_on = ["app.engine.movement", "app.schemas"]`. Importing `app.engine.world_clock`, `app.engine.mentions`, or `app.engine.phase1_pre` inside `backend/app/engine/parties/schedule_insight.py` or `zone4_prompts.py` fails `tach check` immediately. Also, `app.engine.movement` does **not** export private routine lookup helpers like `_find_latest_occurrence_at_or_before`.
- **Mitigation:**
  - Parse timestamps strictly via `parse_routine_world_timestamp` (`app.engine.movement`) or `parse_canonical_world_timestamp` (`app.schemas.party`) and stdlib `datetime`/`timedelta`.
  - Implement the lightweight current-slot lookup directly inside `schedule_insight.py` using `parse_routine_hhmm` (`app.schemas.party`) across a 7-day lookback—leaving `backend/app/engine/movement/` completely untouched.
  - Pass pre-extracted `addressed_character_ids: set[str] | None` from `zone4_ephemeral.py` (`app.engine.context`) into `render_zone4_party_and_movement_blocks(...)` so `app.engine.parties` never imports `app.engine.mentions`.
  - Enforce a strict acyclic intra-package DAG inside `backend/app/engine/parties/`: `lifecycle.py` ← `schedule_insight.py` ← `cognition_prompts.py` & `zone4_prompts.py`.

---

### 3. Missing World Timestamp Fallback in `cognition/runner.py`
- **Trap:** `backend/app/engine/cognition/runner.py:378-382` computes `eff_world_time` (falling back to `world.global_rules.starting_timestamp`), yet line 510 passes raw `world_timestamp=world_timestamp` to `render_cognition_party_context(...)`. Direct callers that omit `world_timestamp` (such as `generate_clerk_cognition`) pass `None`, which silently disables Mode 2 routine/appointment insight.
- **Mitigation:**
  - Update `backend/app/engine/cognition/runner.py:510` to pass `world_timestamp=eff_world_time or None`, and test this fallback path explicitly.

---

### 4. Pydantic v2 Local LLM JSON Grammar & Frontend Type Parity (`AGENTS.md`)
- **Trap:**
  - Adding `touches_schedule: bool = False` to `PreTurnLLMOutput` without adding `"touches_schedule"` to `_PRE_TURN_LLM_REQUIRED_KEYS` (`backend/app/schemas/turn/pre_turn.py:250-262`) omits it from JSON Schema `required` (breaking `test_audit_batch2_care_cognition.py:358` and letting local Ollama/llama.cpp constrained decoders drop the key).
  - Omitting `touches_schedule?: boolean;` on `frontend/src/types/mechanics.ts` (`PreTurnAnalysis`) leaves frontend TS types out of sync with the `phase1_complete` SSE payload.
  - Using wrong Phase 1 entry-point names (`run_heuristic_pre_turn` / `run_phase1_pre_turn` do not exist; actual entry points are `_build_heuristic_llm_output` in `heuristics.py:213` and `run_phase1_pre_analysis` in `analysis.py:474`) would leave offline fallback broken.
- **Mitigation:**
  - Append `"touches_schedule"` to `_PRE_TURN_LLM_REQUIRED_KEYS` (inherited by both `PreTurnLLMOutput` and `PreTurnWithRoutingLLMOutput`).
  - Document `- touches_schedule (bool)` concisely in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (`backend/app/prompts/defaults.py`) with zero new prompt keys (`test_prompt_governance.py`).
  - Populate `touches_schedule=detect_schedule_query_heuristic(user_message)` inside `_build_heuristic_llm_output` (`heuristics.py:213`), which covers both `heuristic_pre_turn_analysis` and `_invoke_phase1_llm_or_heuristic` fallback (`analysis.py:457`).
  - Add `touches_schedule?: boolean;` to `PreTurnAnalysis` in `frontend/src/types/mechanics.ts`.

---

### 5. Secret-Location & Label Leakage (`non_secret_reachable_location_ids`)
- **Trap:** Secret destinations behind undiscovered `is_secret` edges can exist across `routine_entries`, `appointments`, `route_stops`, `delayed_target_location_id`, `status_reason` (e.g., `"Target location '<secret_id>' no longer exists."`), and even Cognition destination/label matching inside `cognition_references_schedule`.
- **Mitigation:**
  - Route every stop across all 3 layers through one shared redaction check against `SECRET_ROUTINE_LOCATION_SENTINEL` and `non_secret_reachable_location_ids`.
  - When hidden, keep only the **time / date / weekday** slot and emit **`private/undisclosed business`** with `label` stripped.
  - Mask `status_reason` to `"Route currently blocked"` whenever any stop is hidden/unreachable or `"Target location '"` appears in `status_reason`.
  - Keep `non_secret_reachable_location_ids` enforced even when `unlock_lore=True` (matching `context_setup.py`), and ensure `cognition_references_schedule` **never** matches destination names or `label`s of secret stops.

---

### 6. Urgency Conflation, Excused-Departure Interference & Double Rendering
- **Trap:**
  - Mixing passive awareness into `<routine_schedule>` / `<schedule_pressure>` risks premature `excuse_self` triggers or panic.
  - Rendering `<character_schedule_context>` for a character/party already in `<excused_departure>` (`departing_solo_ids` / `departing_party_ids`) when `not pre_turn.touches_schedule` clutters or contradicts the exit directive (breaking clean separation expected by `test_narrative_routines.py:661-664`).
- **Mitigation:**
  - Render passive insight in dedicated **`<schedule_awareness>`** (Cognition) and **`<character_schedule_context>`** (Zone 4) blocks separate from `<routine_schedule>`, `<schedule_pressure>`, and `<excused_departure>`.
  - Exclude `departing_solo_ids` and `departing_party_ids` from Zone 4 `<character_schedule_context>` when `not pre_turn.touches_schedule`.
  - Never alter `is_unit_eligible_for_excused_departure` or `resolve_character_travel_intent_enum`.

---

### 7. Multi-Character Zone 4 Metagaming, Deception Override & NPC-Party Duplication
- **Trap A (Cross-NPC Metagaming & Bystander Bloat):** Dumping every bystander's schedule into shared Zone 4 invites NPC A to metagame NPC B's plans.
- **Trap B (Shared NPC-Party Duplication):** When 2+ members of the same NPC party are selected in Zone 4, rendering the party's identical 8-line Group schedule separately for each member wastes tokens.
- **Trap C (Overriding Deception/Deflection):** A guarded NPC may decide in Cognition `<plan>` to deflect or lie about their plans, only for Phase 4 to blurt out the raw Zone 4 schedule entry.
- **Mitigation:**
  - Scope Zone 4 `<character_schedule_context>` strictly to relevant characters (invited targets, addressed/active speakers on `touches_schedule`, or Cognition-triggered characters).
  - Deduplicate shared NPC-party Group schedules when 2+ co-located members of the same NPC party are included (`Group '<name>' (<member names>)`), appending individual paused personal schedules only where present.
  - Include an explicit epistemic & Cognition-first directive inside `<character_schedule_context>`.

---

### 8. ReDoS Hygiene & Trigger False-Positive Control (`AGENTS.md`)
- **Trap:** Broad tokens like `"meet"`, `"busy"`, `"later"`, `"plans"`, or matching the current room name (`active_location_id`) inside `cognition_references_schedule` fire Tier 2 on ordinary non-schedule turns (*"meet their gaze"*, *"keep them busy"*, *"Scan Market Square"* while already in `Market Square`). Nested regex quantifiers also trigger CodeQL `py/polynomial-redos`.
- **Mitigation:**
  - Use strictly linear `in` substring/token checks and simple non-overlapping `\b...\b` regexes (`\b\d{1,2}:\d{2}\b`) in both `detect_schedule_query_heuristic` and `cognition_references_schedule`.
  - In `cognition_references_schedule`, require high-precision schedule phrases (excluding standalone `"meet"`, `"busy"`, `"later"`, `"plans"`), and only match non-secret stop `label`s (`>= 4` chars) or destination names (`>= 4` chars) whose `location_id != active_location_id`.

---

### 9. Appointment/Route Edge States, Custom Calendars & Backward Compatibility
- **Trap:** Stale expired appointments (`now_dt > miss_dt`), active lingering appointments (`arrived_at` set, `now_dt < completion_dt`), completed non-looping routes (`status == "arrived"` or `target_index >= len(route_stops)`), `in_transit=True`, custom calendars (`parse_world_timestamp is None`), and direct test callers omitting new optional kwargs can cause crashes, phantom stops, or regressions.
- **Mitigation:**
  - Explicitly handle `arrived_at` lingering, overdue `(sched_dt, miss_dt]`, expired `> miss_dt` skipping, completed route suppression, `in_transit=True` defensive formatting, and custom-calendar Mode 1 fallback (`route_stops` without crashing on `routine_entries`/`appointments`).
  - Bound Tier 2 outputs (4 route stops, 4 appointments, 6 today routine entries, 4 condensed weekday lines + `(+N more)` markers).
  - Keep all new parameters on `render_cognition_party_context` and `render_zone4_party_and_movement_blocks` optional with safe defaults (`None` / `False`).
