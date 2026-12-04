---
feature: two-step-clerk-location-improvisation
target_version: 0.83.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Architectural Review — Two-Step Clerk Spatial Improvisation

## 1. Edge Cases, Traps & Mitigations

### Trap 1: Shared Generic Place-Noun False Positives, Curly Apostrophes & Shorthand Names
- **Risk**:
  1. Naive token intersection sees `"office"` in both `"Headmistress's Office"` and `"Student Council Office"` (or `"dorm"` in `"Dorm E-4"` and `"Dorm E-7"`) and concludes they match, failing to trigger Mode B disambiguation on the exact bug case from *Adventures in VN Sceneary*.
  2. `normalize_location_name_key` (`spatial_geometry.py`) only lowercases and strips leading `"the "`/`"a "`/`"an "`—it does **not** normalize curly apostrophes (`\u2019` in `"Headmistress’s Office"`), possessive `'s`, parentheses, or em-dashes.
  3. Conversely, stripping generic place nouns without a subset check would treat `"The Garden"` → `"The Rose Garden"` or `"The Hall"` → `"The Great Hall"` as empty-overlap mismatches and fire unnecessary Mode B LLM calls.
- **Mitigation**:
  - Normalize curly apostrophes (`’` → `'`), strip possessive `'s`, and split on punctuation/dashes/parens into lowercase tokens (`all_tokens` minus stopwords, `distinctive_tokens` minus stopwords + curated generic architectural/place-type nouns).
  - Extract normalized alphanumeric room/unit identifiers (e.g., `14c`, `e4` from `E-4`/`E4`, `202`) using a bounded, linear regex and **always** trigger Mode B whenever `entered_codes` is non-empty and differs from `target_codes` (or `target_codes` is empty).
  - Apply the 4-case predicate in `spatial_improviser.py`:
    - Case 1: Unit-code conflict → **trigger Mode B**.
    - Case 2: `entered_distinctive` is empty AND `entered_all` is a non-empty subset of `target_all` (e.g., `"The Garden"` → `"The Rose Garden"`, `"The Office"` → `"Headmistress’s Office"`) → **skip Mode B**.
    - Case 3: `entered_distinctive` is empty AND `entered_all` is NOT a subset of `target_all` (e.g., `"The Cellar"` → `"The Bar"`) → **trigger Mode B**.
    - Case 4: `entered_distinctive` is non-empty AND `(entered_distinctive & target_distinctive)` is empty → **trigger Mode B**.

### Trap 2: Monkeypatch & Test-Stub Compatibility Seams (`complete_structured` & `llm_client` Facade)
- **Risk**: Existing backend test suites (`test_campaign_lore_gm_and_major_events.py`, `test_offscreen_movement_engine.py`, `test_narrative_routines.py`, `test_tracked_location_props.py`, `test_parties.py`, `test_arc_objectives_and_cognition_bridge.py`, `test_turn_pipeline_decomposition.py`, `test_runtime_spatial_improvisation.py`) monkeypatch `llm_client.complete_structured` (or `phase5_clerk.llm_client`) with fake functions that:
  1. Dispatch on `if schema_cls is WorldPostTurnDelta:` (or `if response_model is WorldPostTurnDelta:`), and
  2. May only accept `(messages, schema_cls, *, profile=None)` without a `json_schema=` kwarg.
  3. May return a `WorldPostTurnDelta(transition_type="improvise_new", improvised_location=ImprovisedLocationSpec(...))` directly in tests.
- **Mitigation**:
  - Keep `schema_cls=WorldPostTurnDelta` in `_compute_world_delta` (do **not** replace `WorldPostTurnDelta` with a separate primary schema class).
  - Inspect `inspect.signature(client.complete_structured)` before passing `json_schema=build_primary_world_clerk_json_schema()` (pass `json_schema` only when accepted or `VAR_KEYWORD` is present, matching `phase4_prose.py` / `stage0_dispatch.py`).
  - In `spatial_improviser.py`, always acquire the client via `resolve_clerk_llm_client()` from `app.engine.clerk.context` (never import `llm_client` directly) so monkeypatches on `app.engine.phase5_clerk.llm_client`, `app.engine.phase4_clerk.llm_client`, or `app.engine.clerk.pipeline.llm_client` intercept Step 2 calls identically to Step 1.
  - In Step 2A, skip the hydration micro-call whenever `world_delta.improvised_location is not None`, preserving full backwards compatibility with existing tests and offline heuristics.

### Trap 3: Phase 5 Facade & Kwarg Compatibility (`phase5_clerk.py`, `phase5_dispatch.py`)
- **Risk**: Tests monkeypatching `run_phase5_post_turn_clerk` with fixed keyword arguments might break if `phase5_dispatch.py` unconditionally passes a new `improvise_location_prompt_template` parameter to a mocked callable without `**kwargs`.
- **Mitigation**:
  - Add `improvise_location_prompt_template: str | None = None` as an optional default parameter on `ClerkTurnContext` (`context.py`) and `run_phase5_post_turn_clerk` (`pipeline.py`), keeping `phase5_clerk.py` re-exports intact.
  - Check `inspect.signature(phase5_runner)` in `phase5_dispatch.py` before passing `improvise_location_prompt_template` in both `_run_phase5_worker` and `execute_retry_turn_phase5` (pass only when accepted or `VAR_KEYWORD` is present).

### Trap 4: Pydantic v2 + Local LLM JSON Grammar Compliance (`required` Keys, `$defs` Pruning & Null Spec Guard)
- **Risk**:
  1. Per global engineering guardrails, Pydantic v2 omits fields with default values from JSON Schema `required` lists, allowing constrained local decoders (Ollama/llama.cpp GBNF) to skip keys.
  2. If `build_primary_world_clerk_json_schema()` deletes `improvised_location` from `properties` without also removing it from `required` and pruning orphaned `$defs["ImprovisedLocationSpec"]`, GBNF compilation can fail or bloat grammar size.
  3. On non-grammar or fallback OpenAI providers, Mode B could return `LocationDisambiguationResult(decision="improvise_new", improvised_location=None)`.
- **Mitigation**:
  - Ensure `LocationDisambiguationResult` sets `model_config = ConfigDict(json_schema_extra=lambda schema: schema.update(required=list(schema.get("properties", {}).keys())))` (matching `WorldPostTurnDelta` and `ImprovisedLocationSpec`).
  - When building `build_primary_world_clerk_json_schema()`, strip `improvised_location` from `properties` and `required`, and prune `$defs["ImprovisedLocationSpec"]` (while keeping any still-referenced `$defs` such as `MajorEventSpec` and `PropClaim`). Verify with unit tests.
  - When Mode B returns `decision == "improvise_new"` with `improvised_location is None`, synthesize the deterministic fallback `ImprovisedLocationSpec` from `entered_location_name` + travel cues (reusing the Mode A fallback helper) and promote to `improvise_new` without firing a 3rd LLM call.

### Trap 5: Exact-Match Coercion vs. `stage1_spatial._apply_duplicate_name_guard` & Secret-Edge Security
- **Risk**:
  1. `stage1_spatial._apply_duplicate_name_guard` (line 57) early-returns when `world_delta.improvised_location is None`, and `resolve_spatial_transition` (lines 345–349) only calls `_handle_improvise_new` when `improvised_location is not None`. Therefore, skipping Mode A hydration when `entered_location_name` exact-matches a neighbor or known candidate without coercing `transition_type` would silently drop the transition to `stay`!
  2. In Mode B, if `entered_location_name` exact-matches a *different* known location or candidate than `target_location_id`, skipping Mode B without updating `target_location_id` would leave the wrong target ID in place; similarly, an invalid/missing `target_location_id` paired with an unmapped `entered_location_name` needs handling.
  3. Neither Mode A coercion nor Mode B snapping may bypass `cand.has_hidden_secret_direct_edge` when `not ctx.gm_unlocked_spatial`.
- **Mitigation**:
  - In Mode A (`improvise_new` with `improvised_location is None`), if `entered_location_name` exact-matches `active_location` (→ `stay`), a neighbor (→ `move_existing`), or a candidate (→ `move_existing` if retrace phrasing + `shortest_path`, else `connect_existing` with `target_location_id = cand.location.id` and `improvised_link = None`), perform the exact same coercion as `_apply_duplicate_name_guard` before skipping the Mode A LLM call.
  - In Mode B, run the full resolution & exact-match table (`target_loc` exact match → no-op; other neighbor exact match → `move_existing`; other candidate exact match → `move_existing`/`connect_existing` with `improvised_link = None`; `active_location` exact match → no-op; `target_loc is None` → Mode A hydration) before running the 4-case mismatch predicate.
  - Never mutate SQLite inside `spatial_improviser.py`; always clear stale `improvised_link = None` on candidate coercion so `stage1_spatial.resolve_spatial_transition(ctx)` remains the single commit authority enforcing `has_hidden_secret_direct_edge`, `_calibrate_connect_existing_link`, `_handle_improvise_new`, and `created_at_turn_id` branch isolation.

### Trap 6: Legacy Custom Prompt Presets & `PROMPTS_METADATA` `required_tags`
- **Risk**:
  1. `test_prompts_and_presets.py` asserts every built-in preset prompt satisfies `PROMPTS_METADATA` `required_tags` (`PreTurnAnalysis` for `clerk_pre_turn_system`, `WorldPostTurnDelta` for `clerk_post_turn_system`).
  2. Existing users who cloned or customized a Prompt Preset before this feature will not have `"clerk_improvise_location_system"` in stored `prompts_json`, and their saved `"clerk_post_turn_system"` may still reference `improvised_location` instead of `entered_location_name`.
  3. `clerk_improvise_location_system` serves BOTH Mode A (`ImprovisedLocationSpec`) and Mode B (`LocationDisambiguationResult`).
- **Mitigation**:
  - Preserve `PreTurnAnalysis` and `WorldPostTurnDelta` in the updated defaults for `clerk_pre_turn_system` and `clerk_post_turn_system`, and give `clerk_improvise_location_system` `available_variables: []` and `required_tags: []` with shared spatial-authoring + alias-vs-distinct-room rules (letting `spatial_improviser.py`'s user prompt specify Mode A vs. Mode B output instructions and `complete_structured` enforce the exact Pydantic schema).
  - `resolve_effective_prompts` automatically backfills missing keys from `FACTORY_DEFAULT_PROMPTS`, and Step 1's `build_primary_world_clerk_json_schema()` strips `improvised_location` while keeping `entered_location_name` in the constrained JSON Schema so even legacy custom presets benefit cleanly.

### Trap 7: Code-Size Budgets & `tach` Layer Boundaries
- **Risk**: `stage0_dispatch.py` is currently 588 LOC; stuffing mismatch detection, prompt assembly, telemetry, and fallback builders into `stage0_dispatch.py` or `stage1_spatial.py` would crowd the 800-LOC budget and push functions toward 150 LOC. Also, `app.engine.clerk` in `backend/tach.toml` does not currently list `app.security` in `depends_on`.
- **Mitigation**:
  - Isolate all Step 2 logic in a new focused module `backend/app/engine/clerk/spatial_improviser.py` (target ~200–320 LOC, small single-purpose helpers well under 150 LOC).
  - Add `"app.security"` to `[[modules]] path = "app.engine.clerk"` in `backend/tach.toml` so `sanitize_log_value` imports pass `tach check`.
  - Keep `defaults.py` exempt as the declarative prompt catalog (`scripts/check_code_budgets.py`).

### Trap 8: ReDoS & Log Injection Hygiene
- **Risk**: Regexes parsing room codes or prose fragments on untrusted strings could trigger CodeQL `py/polynomial-redos`; logging raw `entered_location_name` or target names could trigger `py/log-injection`.
- **Mitigation**:
  - Use strictly bounded, non-overlapping character classes (`\b[a-z]{0,4}-?\d{1,5}[a-z]{0,2}\b` or linear string splitting) in `spatial_improviser.py`.
  - Pass all dynamic strings (`campaign_id`, `entered_location_name`, `target_name`, `exc`) through `sanitize_log_value(...)` before logging.

### Trap 9: Step 1 vs. Step 2 Error & Offline Isolation (and Pre-Existing Fast-Path Scope Note)
- **Risk**:
  1. In `stage0_dispatch.py`, `_compute_world_delta` wraps Step 1 in `try ... except ContentFilterBlockedError: raise ... except Exception:` (falling back to `heuristic_world_post_turn_delta` when `allow_offline_fallback` is `True`). Running Step 2 inside Step 1's `try:` block without isolated error handling would discard Step 1's valid `WorldPostTurnDelta` (clock, secrets, props, flags, major_event) on a Step 2 timeout; running Step 2 unconditionally after `except Exception:` would make a dead LLM call after Step 1 already fell back offline.
  2. *Scope note (known pre-existing behavior)*: `should_fast_path_passive_bystander` uses `ctx.player_moved_intent` from Phase 1 (`pre_turn.spatial_intent != "stay"`). If Phase 1 says `"stay"` while Phase 4 unexpectedly moves and Phase 5 promotes to `improvise_new`, fast-pathed party followers still follow deterministically in Stage 3 (`stage3_inventory_parties.py`), and fixing Phase 1's corridor-vs-room prompt reduces Phase 1 false-`stay` / false-`move_known` rates upstream.
- **Mitigation**:
  - Track `used_live_llm = True` on Step 1 success in `_compute_world_delta`, and call `await resolve_spatial_improvisation_step2(ctx, w_delta)` **outside** Step 1's `except Exception:` block only when `used_live_llm` is `True`.
  - Inside `resolve_spatial_improvisation_step2`, re-raise `ContentFilterBlockedError` immediately while catching all other exceptions internally to run the graceful deterministic fallback—preserving Step 1's delta and guaranteeing sequential-mode 1-in-flight discipline.
