---
feature: deterministic-wait-and-custom-picker
target_version: 0.92.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Deterministic `/wait` Time Advancement & Narrator Custom Time/Duration Picker

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/deterministic-wait-and-custom-picker` (`feat/deterministic-wait-and-custom-picker`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Canonical `/wait` Parser & Schemas
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, compliant with `backend/tach.toml` and CodeQL `py/polynomial-redos` / `py/stack-trace-exposure` hygiene.)*

- [x] Extend `backend/app/engine/world_clock.py`:
  - Define `class WaitValidationError(ValueError)` carrying a curated `user_message: str`.
  - Define `WaitParseResult` dataclass (`kind: Literal["relative", "absolute", "fallback", "invalid"]`, `minutes: int | None`, `target_timestamp: str | None`, `error_message: str | None`).
  - Add `format_wait_duration_label(minutes: int) -> str` (e.g., `90 -> "1h 30m"`, `120 -> "2h"`, `1440 -> "1d"`).
  - Add `parse_wait_interval_minutes(raw_arg: str, current_timestamp: str | None) -> WaitParseResult` with strictly anchored linear-time patterns (no overlapping quantifiers), stripping optional leading `"wait "` / `"wait for "` so `/wait 1h 30m`, `narrator_directive="wait 1h 30m"`, and unwrapped `[Advance the story: wait for 1h 30m]` parse identically:
    - Anchored relative durations (`30m`, `45 min`, `1.5h`, `1h 30m`, `2h15m`, `1d 4h`, `2 days`, `1 week`, `half an hour`, `quarter hour`, `an hour`, `three hours`, `a couple of hours`, with optional leading `for`/`about`/`around`/`roughly`).
    - Anchored absolute targets on canonical `YYYY-MM-DD HH:MM` clocks (optional leading `until`/`till`/`til`/`to`/`by` + optional `the`; `YYYY-MM-DD HH:MM`; `tomorrow` + clock/named; 24h `HH:MM`; 12h `H(:MM) am/pm` / `H o'clock`; named times `dawn`/`sunrise`/`morning`/`noon`/`midday`/`afternoon`/`dusk`/`sunset`/`evening`/`night`/`midnight`; `overnight`/`through the night`).
    - Reject zero/negative spans, `> MAX_TURN_ELAPSED_MINUTES_SANITY` (`43,200`), past explicit timestamps, or bare target times matching `current_timestamp` (`delta == 0` without `tomorrow`) as `kind="invalid"`.
    - Return `kind="fallback"` for empty inputs, vague quantifiers (`"a few"`, `"several"`, `"a moment"`, `"a few moments"`, `"a while"`, `"a bit"`), narrative/conditional cues (`"until Yulia arrives"`, `"2h or until someone knocks"`, `"20m after the 5pm bell"`), or absolute cues on custom calendars.
  - Add `resolve_target_timestamp_minutes(target_timestamp: str, current_timestamp: str | None) -> WaitParseResult` to validate explicit `TurnSubmitRequest.target_world_timestamp` (rejecting non-canonical clocks, invalid format, `delta <= 0`, or `delta > 43,200` as `kind="invalid"`).
  - Update `advance_world_timestamp()` so non-canonical custom calendars fold an existing trailing `(+Nm)` suffix cleanly instead of stacking `(+30m) (+15m)`.
- [x] Extend turn schemas:
  - `backend/app/schemas/turn/records_and_requests.py`: add `target_world_timestamp: str | None = Field(default=None, max_length=32, ...)` to `TurnSubmitRequest`.
  - `backend/app/schemas/turn/pre_turn.py`: add `locked_elapsed_minutes: int | None = Field(default=None, ge=1, le=MAX_TURN_ELAPSED_MINUTES_SANITY, ...)` to `PreTurnAnalysis` (default `None` for backward compatibility).
- [x] Add unit tests for `world_clock.py` in `backend/tests/test_deterministic_wait.py` covering relative compound spans, fractional hours, absolute 12h/24h/named/tomorrow/full-date targets, `delta == 0` rejection, `> 43,200` rejection, negative rejection, vague/conditional/mixed fallback, and custom calendar non-stacking `(+Xm)`.

---

## Stage 2: Turn Execution, Error Surfacing & Phase 5 Clock Lock Wiring
- [x] Update `backend/app/routers/campaign_routes/turn_exec/types.py` and `turn_streaming.py`:
  - Add `locked_wait_minutes: int | None = None`, `locked_wait_target_timestamp: str | None = None`, and `effective_narrator_directive: str | None = None` to `TurnExecutionContext`.
  - In `format_sse_error_event` (`turn_exec/types.py`), handle `WaitValidationError` explicitly by emitting `exc.user_message` in the SSE `error` frame (never swallowed by the generic non-409 `HTTPException` message or `ValueError` fallback).
  - In `submit_campaign_turn_sync` (`turn_streaming.py`), catch `WaitValidationError` and raise `HTTPException(status_code=422, detail=exc.user_message)`.
- [x] Update `backend/app/routers/campaign_routes/turn_exec/context_setup.py`:
  - Validate `req.target_world_timestamp` (raise `WaitValidationError` if `narrative_mode != "advance"`, if both `duration_minutes` and `target_world_timestamp` are set, or if `resolve_target_timestamp_minutes` returns `invalid`).
  - Resolve `locked_wait_minutes` and `locked_wait_target_timestamp` for `narrative_mode == "advance"` from `req.target_world_timestamp`, else `req.duration_minutes`, else `parse_wait_interval_minutes` (reading `req.narrator_directive` or inner directive of `[Advance the story: ...]`); raise `WaitValidationError` on `kind == "invalid"`.
  - In `_validate_and_finalize_user_message`: keep caller-supplied non-empty `req.user_message` intact (preserving `test_narrator_meta_actor.py` and custom swipe messages); when `req.user_message` is empty and `narrative_mode == "advance"`, synthesize readable messages (`[Advance the story: wait for 1h 30m]` or `[Advance the story: wait until 08:00 (8h 45m)]`).
  - Populate `ctx.effective_narrator_directive` (defaulting to `ctx.req.narrator_directive`, enriched with exact start → end clock & time-of-day transition via `describe_world_timestamp` when `ctx.locked_wait_minutes` is resolved, without mutating `ctx.req.narrator_directive`).
- [x] Update `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py` and `phase4_stream.py`:
  - In `phase1_to_3.py:_build_narrator_pre_turn`: persist `locked_elapsed_minutes=ctx.locked_wait_minutes` on `ctx.pre_turn`.
  - Pass `ctx.effective_narrator_directive` (instead of `ctx.req.narrator_directive`) to `resolve_phase2_turn_context` (`phase1_to_3.py`), `_assemble_p4_messages` (`phase4_stream.py`), and `stream_phase4_prose` (`phase4_stream.py`), keeping `zone4_ephemeral.py` untouched (`0` LOC added).
- [x] Update Phase 5 Clerk (`stage0_dispatch.py`, `stage2_clock_reveals_props.py`, `heuristics.py`):
  - `stage0_dispatch.py`: when `ctx.completed_turn.pre_turn.locked_elapsed_minutes` is set, annotate `world_user_prompt` with the locked duration and target clock so the Clerk focuses on `scene_flags` / `notable_event_summary`.
  - `stage2_clock_reveals_props.py`: when `locked_wait = ctx.completed_turn.pre_turn.locked_elapsed_minutes` is present:
    - Canonical calendar: hard-lock `turn_elapsed = max(locked_wait, ctx.min_travel_minutes)` and `new_timestamp = advance_world_timestamp(ctx.current_timestamp, turn_elapsed)` (ignoring Clerk `elapsed_minutes` / `new_world_timestamp`).
    - Custom calendar: hard-lock `turn_elapsed = max(locked_wait, ctx.min_travel_minutes)`; keep Clerk's non-empty `world_delta.new_world_timestamp` if provided, otherwise use folded `advance_world_timestamp(ctx.current_timestamp, turn_elapsed)`.
  - `heuristics.py`: honor `pre_turn.locked_elapsed_minutes` directly in `heuristic_world_post_turn_delta`.
- [x] Add backend integration/pipeline tests in `backend/tests/test_deterministic_wait.py`:
  - Live Clerk LLM returning wrong `elapsed_minutes` / `new_world_timestamp` is overridden by locked `/wait`.
  - Narrative `/wait until Yulia arrives` falls back to the Clerk LLM.
  - Both `/turns/stream` (SSE `error` frame) and `/turns` (HTTP `422`) surface curated `WaitValidationError.user_message` on invalid `target_world_timestamp` or `/wait 0m` / `/wait until <exact_now>`.
  - Phase 4 Narrator prompt receives `effective_narrator_directive` with start → end clock transition.
  - `retry_turn_phase5` preserves the exact locked elapsed time from `pre_turn.locked_elapsed_minutes`.
  - Custom calendar `/wait 2h` locks `campaign_elapsed_minutes` & CARE decay without stacking `(+Xm)`.
- [x] **Stage 2 Incremental Verification:** `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_deterministic_wait.py tests/test_world_clock.py tests/test_narrator_meta_actor.py`

---

## Stage 3: Frontend Types, Helpers & Pass Time Custom Picker UI
*(Keep all `.ts`/`.tsx` files `<= 800 LOC`, `04a-chat-stage-and-arrival.css` `<= 1,200 LOC`, `15-responsive.css` `<= 1,200 LOC` [currently 1,128 LOC], compliant with `frontend/.dependency-cruiser.cjs`.)*

- [x] Update frontend types & turn-action hook:
  - `frontend/src/types/turn.ts`: add `target_world_timestamp?: string | null` to `TurnSubmitOptions` and `targetWorldTimestamp?: string | null` to `CampaignTurnSendOptions`.
  - `frontend/src/types/mechanics.ts`: add `locked_elapsed_minutes?: number | null` to `PreTurnAnalysis`.
  - `frontend/src/hooks/useCampaignTurnActions.ts`: forward `opts.targetWorldTimestamp` as `target_world_timestamp` in `streamCampaignTurn`.
- [x] Create `frontend/src/components/chat/composer/passTimeHelpers.ts`:
  - Pure canonical clock helpers (`parseCanonicalClock`, `formatCanonicalClock`, `addMinutesToCanonicalClock`, `formatWaitDurationCompact`, `computeDefaultCustomUntilTarget`, `computeUntilTargetPreview`, `computeDurationPreview`) reusing `isWorldClockParseable` / `splitAppointmentTimestamp` patterns.
  - Bounds constants matching `MAX_TURN_ELAPSED_MINUTES_SANITY` (`43_200` minutes = 30 days).
  - `buildUntilMorningWaitSpec(worldTimestamp)` returning `{ targetWorldTimestamp, displayLabel, tooltip }` on canonical clocks or `{ customText: "wait until morning", tooltip }` on custom calendars.
- [x] Create `frontend/src/components/chat/composer/PassTimeDrawer.tsx` and wire through `ComposerDrawers.tsx`, `ChatComposer.tsx`, `ChatStage.tsx`, `useTurnSubmission.ts`, `useTurnEditAndActions.ts`, and `chatStageHelpers.ts`:
  - Pass optional `worldTimestamp?: string | null` down `ChatStage -> ChatComposer -> ComposerDrawers -> PassTimeDrawer` (keeping `worldTimestamp` optional so existing 11 `<ChatComposer>` test suites compile cleanly).
  - Append optional 5th parameter `targetWorldTimestamp?: string | null` to `handleInvokeNarrator(mode, directive?, durationMinutes?, proseGuidance?, targetWorldTimestamp?)`.
  - Render quick presets (`5 min`, `15 min`, `30 min`, `1 hour`, `4 hours`, `Until Morning`) + **`Custom`** toggle button (`type="button"`, `aria-expanded`).
  - Render compact **`Until time`** | **`Duration`** mode switcher inside the expanded Custom panel:
    - `Until time` (default on canonical clocks; disabled with tooltip `"Requires a YYYY-MM-DD HH:MM world clock"` on custom calendars): `Today` / `Tomorrow` / `+2d` quick chips + native `<input type="date">` (`min=currentDate`, `max=currentDate+30d`) + `<input type="time">` with `color-scheme: dark`, live 24-hour preview `→ YYYY-MM-DD HH:MM (+Xh Ym)`, inline past-time hint with 1-click `"Use Tomorrow"` `type="button"` helper.
    - `Duration` (available on all worlds; default on custom calendars): `Days` (`0..30`), `Hours` (`0..23`), `Minutes` (`0..59`) numeric inputs with live readout (`+1h 30m` + target timestamp on canonical clocks).
    - Every `<button>` inside `PassTimeDrawer.tsx` has `type="button"`; every `<input>` intercepts `Enter` with `e.preventDefault(); e.stopPropagation();` to submit the valid custom wait instead of submitting the outer `<form>` in `ChatComposer`.
    - `Escape` closes the Pass Time tray cleanly via `ChatStage.tsx`'s global listener; re-anchor defaults when `worldTimestamp` changes.
  - Atomic typed `/wait` & swipe/edit cleanup:
    - Remove `parseWaitSlashDurationMinutes` from `useTurnSubmission.ts` and `chatStageHelpers.ts`, and update `frontend/src/components/chat/__tests__/turnPipelineUiDecomposition.test.tsx` (lines 33, 373) in the same edit.
    - In `useTurnSubmission.ts`, typed `/wait` sends `narrativeMode: "advance"`, `narratorDirective: arg || "a few moments"`, `durationMinutes: null`, and readable non-empty `userMessage` (`[Advance the story: wait ...]`) so `LiveStreamState.userMessage` renders immediately and backend `parse_wait_interval_minutes` resolves everything uniformly.
    - Format readable wait labels (`formatWaitDurationCompact`) in `handleInvokeNarrator`.
    - In `useTurnEditAndActions.ts:buildReplayOptions`, use `turn.pre_turn?.locked_elapsed_minutes ?? narratorOpts.durationMinutes` for swipes/retries; keep `useTurnSubmission.ts:417` (`inferNarratorTurnOptions(editingTurn, cleanRaw)`) free of old `locked_elapsed_minutes` so edited `/wait` directives re-parse on the backend; update `inferNarratorTurnOptions` in `chatStageHelpers.ts` to parse both legacy (`N minutes`) and human-readable (`1h 30m`, `(8h 45m)`) messages.
- [x] Add styles in `frontend/src/styles/04a-chat-stage-and-arrival.css` (including flex-wrap responsive layout for `620px`/`820px` so `15-responsive.css` at `1,128 / 1,200` LOC stays safely under budget; use `00-tokens.css` variables, no `!important`, `color-scheme: dark` on `<input type="time">` / `<input type="date">`).
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-narrator-clock`) and run `node frontend/scripts/export-mechanics-catalog.mjs` to update `backend/app/reference/game_mechanics_catalog.json`.

---

## Stage 4: Frontend Tests & Full Verification Matrix
- [x] Add frontend unit & `renderToStaticMarkup` tests (Node-only Vitest, zero `node:*` imports):
  - `passTimeHelpers.ts` math: `Today`/`Tomorrow`/`+2d` day offsets, `<input type="date">` bounds, `delta <= 0` detection, `> 30d` validation, `Duration` bounds, `Until Morning` canonical vs custom calendar behavior, human-readable duration labels.
  - `PassTimeDrawer` rendered markup: canonical clock (presets + expanded `Custom` in `Until time` mode showing 24h target preview, day chips, date/time inputs, and mode toggle) and custom calendar (`Until time` disabled, `Duration` active).
  - `useTurnEditAndActions` / `chatStageHelpers` swipe vs edit-last-turn parity tests.
- [x] Run full verification suite inside `.worktrees/deterministic-wait-and-custom-picker`:
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
  - Frontend: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Code-size budgets: `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - Architecture docs: `backend/.venv/bin/python scripts/generate_arch_docs.py --check` (regenerate via `scripts/generate_arch_docs.py` if new frontend/backend modules change the graph)

---

## Stage 5: Planned Wiki Updates (Deferred to Merge Time)
*(Record only during worktree implementation; apply, verify, and commit to `../cybercantina-wiki` on `master` at merge time.)*

- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`:
  - Update the **Narrator Mode & World Clock** (`/wait`) section with supported deterministic relative formats (`30m`, `1h 30m`, `1.5h`, `2d`), absolute target formats (`until 18:00`, `until 5pm`, `until dawn`, `tomorrow 08:00`), Clerk fallback for narrative/conditional cues (`until Yulia arrives`), and the `Custom` time/duration picker caveat (Phase 4 streams before Phase 5 off-screen movement ticks).
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`:
  - Update the composer **Narrator -> Pass Time...** description to mention the `Until Morning` canonical snap and the `Custom` (`Until time` / `Duration`) selector.
