---
feature: two-step-clerk-location-improvisation
target_version: 0.83.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Two-Step Clerk Spatial Improvisation

## Phased Implementation Checklist

### Phase 1 — Schemas, Prompts & Role Definitions (Atomic Backend + Frontend Key Sync)
- [x] Update `backend/app/schemas/turn/post_turn_world.py` and `backend/app/schemas/turn/__init__.py`:
  - [x] Add `entered_location_name: str | None = Field(default=None, ...)` to `WorldPostTurnDelta` positioned **immediately before** `transition_type` (internal to `WorldPostTurnDelta` only; do **not** add to `PostTurnStateDelta` or `frontend/src/types/`).
  - [x] Keep `improvised_location: ImprovisedLocationSpec | None = None` on `WorldPostTurnDelta` for backwards compatibility with persisted turns, unit tests, and offline heuristics.
  - [x] Add `build_primary_world_clerk_json_schema() -> dict[str, Any]` returning an inlined JSON schema for `WorldPostTurnDelta` that removes `improvised_location` from `properties` and `required` and prunes orphaned `$defs["ImprovisedLocationSpec"]` (preserving still-referenced `$defs` like `MajorEventSpec` and `PropClaim`).
  - [x] Add `LocationDisambiguationResult(BaseModel)` with explicit `required` JSON schema enforcement (`decision: Literal["confirm_existing", "improvise_new"]`, `reason: str`, `improvised_location: ImprovisedLocationSpec | None = None`), and re-export both `LocationDisambiguationResult` and `build_primary_world_clerk_json_schema` from `backend/app/schemas/turn/__init__.py`.
- [x] Update `backend/app/prompts/defaults.py` and `backend/app/prompts/__init__.py`:
  - [x] Add `PROMPT_KEY_CLERK_IMPROVISE_LOCATION = "clerk_improvise_location_system"` to `ALL_PROMPT_KEYS`, `DEFAULT_CLERK_IMPROVISE_LOCATION_SYSTEM` (shared rules for Mode A hydration & Mode B alias-vs-distinct-room disambiguation), `FACTORY_DEFAULT_PROMPTS` (automatically propagated to `BUILTIN_PRESETS`), `PROMPTS_METADATA` (`available_variables: []`, `required_tags: []`), and `backend/app/prompts/__init__.py` exports.
  - [x] Update `DEFAULT_CLERK_PRE_TURN_SYSTEM` with the corridor-label ≠ proxy-room rule (exit `via ...` labels describe passages, not distinct unlisted rooms in the same wing/district), preserving `"PreTurnAnalysis"`.
  - [x] Update `DEFAULT_CLERK_POST_TURN_SYSTEM` to document `entered_location_name`, remove the heavy 11-field `improvised_location` authoring instructions from the primary Clerk prompt, and add the symmetric corridor-label ≠ proxy-room rule + bounded-room vs. micro-zone granularity rules, preserving `"WorldPostTurnDelta"`.
- [x] Update `frontend/src/components/prompts/promptRoleDefinitions.ts` and `frontend/src/components/prompts/__tests__/promptRoleDefinitions.test.ts` atomically:
  - [x] Add `"clerk_improvise_location_system"` under the `"auxiliary"` prompt role in `promptRoleDefinitions.ts`.
  - [x] Update `promptRoleDefinitions.test.ts` (`ALL_18_PROMPTS`, `mappedKeys.length === 18`, `auxiliary` count `8`, and assert `getRoleForPromptKey("clerk_improvise_location_system") === "auxiliary"`).

### Phase 2 — Spatial Improviser Module (`backend/app/engine/clerk/spatial_improviser.py` & `backend/tach.toml`)
- [x] Add `"app.security"` to `[[modules]] path = "app.engine.clerk"` in `backend/tach.toml`.
- [x] Create `backend/app/engine/clerk/spatial_improviser.py` (small single-purpose helpers, `<= 800` LOC total, `<= 150` LOC per function, using `resolve_clerk_llm_client()` from `app.engine.clerk.context` and `sanitize_log_value` for dynamic log values):
  - [x] Implement curly-apostrophe & possessive normalization, stopword + generic place-noun filtering, and bounded linear room/unit code extraction (`14c`, `e4`, `202`).
  - [x] Implement the 4-case mismatch predicate (`has_location_name_mismatch(entered_name, target_name)`): (1) unit-code conflict triggers; (2) empty distinctive tokens + `entered_all <= target_all` skips (`"The Garden"` → `"The Rose Garden"`); (3) empty distinctive tokens + non-subset triggers; (4) non-empty distinctive tokens with empty intersection triggers.
  - [x] Implement Mode A exact-match coercion & hydration check: when `transition_type == "improvise_new"` and `improvised_location is None`, coerce exact matches on `active_location` (`stay`), neighbors (`move_existing`), or candidates (retrace `move_existing` vs `connect_existing` with `improvised_link = None`) without calling the LLM; otherwise run Mode A hydration (`ImprovisedLocationSpec`).
  - [x] Implement Mode B resolution & disambiguation routing: resolve `target_loc` from neighbors/candidates, handle exact matches (same target no-op, different neighbor/candidate snap with `improvised_link = None`, `active_location` no-op), route missing/invalid `target_loc` with unmapped `entered_location_name` directly to Mode A hydration, and run Mode B (`LocationDisambiguationResult`) when `has_location_name_mismatch` is `True`. If `decision == "improvise_new"` and `improvised_location is None`, synthesize the deterministic fallback `ImprovisedLocationSpec` and promote without a 3rd LLM call.
  - [x] Wrap Mode A / Mode B LLM calls in `telemetry_phase_scope("phase5_clerk", "Location Improviser" | "Location Disambiguator")`, using `ctx.improvise_location_prompt_template or get_default_prompt("clerk_improvise_location_system")`.
  - [x] Re-raise `ContentFilterBlockedError` immediately; catch all other secondary errors/timeouts inside `resolve_spatial_improvisation_step2` with deterministic fallbacks (minimal valid `ImprovisedLocationSpec` from `entered_location_name` + `extract_travel_cues` on Mode A failure; preserve Step 1's `move_existing`/`connect_existing` on Mode B failure).

### Phase 3 — Phase 5 Context, Dispatch & Router Wiring
- [x] Update `backend/app/engine/clerk/context.py`, `backend/app/engine/clerk/pipeline.py`, and `backend/app/engine/phase5_clerk.py`:
  - [x] Add optional `improvise_location_prompt_template: str | None = None` to `ClerkTurnContext` and `run_phase5_post_turn_clerk`.
- [x] Update `backend/app/engine/clerk/stage0_dispatch.py`:
  - [x] Surface `pre_turn.spatial_intent` and `pre_turn.target_location_hint` as a soft, non-binding cue in `_build_world_clerk_prompts`.
  - [x] Pass `json_schema=build_primary_world_clerk_json_schema()` to `complete_structured` (signature-guarded via `inspect.signature` for test monkeypatch compatibility).
  - [x] Track `used_live_llm = True` on Step 1 success and invoke `w_delta = await resolve_spatial_improvisation_step2(ctx, w_delta)` **outside** Step 1's `except Exception:` block only when `used_live_llm` is `True` (before emitting `phase4_agent_complete`).
- [x] Update `backend/app/engine/clerk/heuristics.py`:
  - [x] Populate `entered_location_name` in offline `heuristic_world_post_turn_delta` when transitioning to a known or improvised destination (without touching `PostTurnStateDelta`).
- [x] Update `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`:
  - [x] Wire `improvise_location_prompt_template` from `effective_prompts.get("clerk_improvise_location_system")` in both `_run_phase5_worker` and `execute_retry_turn_phase5` (signature-guarded if `phase5_runner` is monkeypatched in tests).

### Phase 4 — Backend Unit & Integration Tests
- [x] Add `backend/tests/test_two_step_clerk_improvisation.py` covering:
  - [x] Schema invariants: `entered_location_name` precedes `transition_type`; `build_primary_world_clerk_json_schema()` omits `improvised_location` from `properties`/`required` and prunes `$defs["ImprovisedLocationSpec"]` while keeping `MajorEventSpec`/`PropClaim`; `ImprovisedLocationSpec` and `LocationDisambiguationResult` mark all properties as `required`.
  - [x] Mode A (`improvise_new` with `improvised_location=None` → Step 2 hydration via `resolve_clerk_llm_client()` including `phase5_clerk.llm_client` monkeypatch seam → `stage1_spatial` + `add_improvised_location` + travel-cue clamping).
  - [x] Mode A exact-match coercion (when Clerk emits `improvise_new` with `improvised_location=None` and `entered_location_name` matches `active_location`, a neighbor, or a candidate known location, coerces cleanly to `stay` / `move_existing` / `connect_existing` with 0 extra LLM calls).
  - [x] Mode B reproduction of *Adventures in VN Sceneary* (`"Student Council Office (Room 14C)"` vs `"Headmistress’s Office"` sharing `"office"` and curly apostrophe → disambiguation promotes to `improvise_new` and creates the new location node).
  - [x] Mode B alias confirmation (`"Mrs. Hargrove's Study"` vs `"Headmistress’s Office"` → `confirm_existing` preserves `move_existing`, no duplicate created) and `decision="improvise_new"` with `improvised_location=None` deterministic fallback promotion.
  - [x] 4-case mismatch predicate & exact-match/target-repair paths: `"Dorm E-7"` vs `"Dorm E-4"` triggers disambiguation; `"The Garden"` vs `"The Rose Garden"` and `"The Great Hall"` vs `"Great Hall"` skip Step 2 with 0 extra LLM calls; mismatched `target_location_id` matching a different neighbor/candidate snaps without LLM; missing `target_location_id` with unmapped name hydrates via Mode A.
  - [x] Hidden-secret-edge security parity (`stage1_spatial` continues blocking unrevealed `has_hidden_secret_direct_edge` when Mode A/B coerces or snaps to a candidate).
  - [x] Graceful fallback & error isolation: Mode A error creates deterministic `ImprovisedLocationSpec`; Mode B error preserves original `move_existing` (preserving Step 1 clock/flags/secrets/props); Step 1 offline fallback skips Step 2; `ContentFilterBlockedError` propagates out of Step 2.
  - [x] Prompt preset exposure (`clerk_improvise_location_system` in `ALL_PROMPT_KEYS`, `FACTORY_DEFAULT_PROMPTS`, `BUILTIN_PRESETS`, `PROMPTS_METADATA`, and `resolve_effective_prompts` fallback on legacy presets) + `phase5_dispatch` & `retry-phase5` wiring (including narrow monkeypatched `phase5_runner` signature).
  - [x] Phase 1 → Phase 5 soft spatial hint present in `world_user_prompt`.

### Phase 5 — Architecture Docs & Full Verification
- [x] Regenerate `docs/architecture/` via `backend/.venv/bin/python scripts/generate_arch_docs.py` and verify `--check` passes.

---

## Planned Wiki Updates (Deferred to Merge Time in `../cybercantina-wiki`)

Per repository worktree protocol, do **not** edit `../cybercantina-wiki` inside the feature branch. Apply and commit these updates when merging to `main`:

1. **`Prompt-Customization-and-Presets.md`**:
   - Add `clerk_improvise_location_system` under the Auxiliary prompts table/section and update the `clerk_post_turn_system` / `clerk_pre_turn_system` notes to mention two-step spatial classification and corridor-vs-room handling.
2. **`Architecture-Turn-Pipeline.md`**:
   - Update the Phase 5 Post-Turn World Clerk section to document the lightweight primary spatial classification (`entered_location_name` + `transition_type`) and conditional secondary hydration/disambiguation micro-call (`clerk_improvise_location_system`).

---

## Verification Matrix

Run inside `.worktrees/two-step-clerk-location-improvisation/` before handoff:
- [x] `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
- [x] `backend/.venv/bin/pytest backend/tests`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
