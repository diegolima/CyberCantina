---
feature: deterministic-wait-and-custom-picker
target_version: 0.92.0
document_type: review
status: completed
last_updated: 2026-12-07
---

# Pre-Implementation Architectural Review
## Deterministic `/wait` Time Advancement & Narrator Custom Time/Duration Picker

---

## Traps, Edge Cases & Planned Mitigations

### 1. `duration_minutes` Dropped Before Phase 5 & `retry_turn_phase5` Lacks `TurnSubmitRequest`
- **Trap:** `TurnSubmitRequest.duration_minutes` (`backend/app/schemas/turn/records_and_requests.py:208-213`) currently only feeds `_build_narrator_pre_turn` in `phase1_to_3.py:249` and `_validate_and_finalize_user_message` in `context_setup.py:529-532`. `run_phase5_and_shield_worker` (`phase5_dispatch.py:107-135`) never passes `duration_minutes` to `run_phase5_post_turn_clerk`, and `retry_turn_phase5` only has the persisted `TurnNodeRecord` (no original `TurnSubmitRequest`). Furthermore, `stage2_clock_reveals_props.py:21` only enforces `max(..., ctx.min_travel_minutes)`, which works as a floor for travel but not as an exact lock for `/wait`.
- **Mitigation:**
  - Persist `locked_elapsed_minutes: int | None = None` on `PreTurnAnalysis` (`backend/app/schemas/turn/pre_turn.py` and `frontend/src/types/mechanics.ts`), populated in `_build_narrator_pre_turn` (`phase1_to_3.py`) from the resolved `ctx.locked_wait_minutes`.
  - In `stage2_clock_reveals_props.py:_advance_clock_and_scene_flags`, read `ctx.completed_turn.pre_turn.locked_elapsed_minutes` and **hard-lock** `turn_elapsed` and `new_timestamp` (overriding `world_delta.elapsed_minutes` and `world_delta.new_world_timestamp` on canonical clocks) so both initial execution and `retry_turn_phase5` produce identical deterministic clock results.

### 2. SSE `format_sse_error_event` Swallows Non-409 `HTTPException.detail`
- **Trap:** In `backend/app/routers/campaign_routes/turn_exec/types.py:158-162`, `format_sse_error_event` explicitly replaces every `HTTPException` whose `status_code != 409` with the generic message `"Invalid turn or party command request."`. Raising `HTTPException(status_code=422, detail=...)` inside `context_setup.py` during `/turns/stream` would silently discard curated wait validation messages (such as `"Target time matches the current clock. Add 'tomorrow' or pick a later time."` or `> 30 days` limits), while raising a bare `ValueError` falls into line `176` (`"Invalid turn request."`).
- **Mitigation:**
  - Define a curated `WaitValidationError(ValueError)` in `backend/app/engine/world_clock.py` carrying `user_message: str`.
  - Raise `WaitValidationError` from `context_setup.py` for invalid wait parameters (`target_world_timestamp` on non-`advance`/non-canonical/past/same/`>43200m`, conflicting `duration_minutes` + `target_world_timestamp`, or `parse_wait_interval_minutes(...).kind == "invalid"`).
  - Catch `WaitValidationError` explicitly in `format_sse_error_event` (`turn_exec/types.py`, emitting `exc.user_message` safely without `str(exc)` exposure) and in `submit_campaign_turn_sync` (`turn_streaming.py`, raising `HTTPException(status_code=422, detail=exc.user_message)`).

### 3. Existing `parseWaitSlashDurationMinutes("1h 30m") -> 1` Bug & Split Client/Server Parsers
- **Trap:** `frontend/src/components/chat/stage/chatStageHelpers.ts:176-184` checks `arg.endsWith("m")` and calls `parseInt("1h 30m", 10)`—returning `1` minute instead of `90`! It also accepts negative numbers (`-5m` -> `422` error from backend `ge=1`), drops fractional hours (`1.5h` -> `90` vs `1`), and duplicates/diverges from backend parsing in `context_setup.py:394-398` and `world_clock.py:195-250`.
- **Mitigation:**
  - Remove `parseWaitSlashDurationMinutes` from `useTurnSubmission.ts` and `chatStageHelpers.ts`, and update `frontend/src/components/chat/__tests__/turnPipelineUiDecomposition.test.tsx` (lines 33, 373) in the same Stage 3 change.
  - For typed `/wait`, `useTurnSubmission.ts` sends `narrativeMode: "advance"` with `narratorDirective: arg || "a few moments"`, `durationMinutes: null`, and a readable non-empty `userMessage` (`[Advance the story: ...]`) so `LiveStreamState.userMessage` renders immediately while streaming and backend `world_clock.py:parse_wait_interval_minutes` acts as the **single source of truth**.
  - Add backend regression tests specifically covering compound spans (`1h 30m`, `2h15m`, `1d 4h`), fractional hours (`1.5h`), and zero/negative rejections.

### 4. Unanchored `extract_time_hint_minutes` False Positives & Polynomial ReDoS Hygiene
- **Trap:** `world_clock.py:extract_time_hint_minutes()` scans anywhere inside arbitrary prose (`re.search`) and checks absolute clock tokens before relative spans. Calling it directly on `/wait` arguments would misparse `/wait until the 6pm shift ends` as `until 18:00`, or `/wait 20m after the 5pm bell` as `until 17:00` instead of falling back or parsing `20m`. Additionally, loose regexes with adjacent overlapping quantifiers (e.g., `\s*(.*?)`) risk `py/polynomial-redos` alerts in CodeQL.
- **Mitigation:**
  - Implement a dedicated, **strictly anchored** `parse_wait_interval_minutes()` parser in `world_clock.py` using `fullmatch` / non-overlapping linear tokenizers (no `.*` or `\s*(.*?)`), stripping an optional leading `"wait "` / `"wait for "` prefix so `/wait 1h 30m`, `narrator_directive="wait 1h 30m"`, and unwrapped `[Advance the story: wait for 1h 30m]` directives parse identically.
  - Only resolve deterministically when the entire trimmed `/wait` argument matches an explicit duration expression or an explicit absolute target (`until <time>`). Any vague quantifier (`a few moments`, `a while`) or conditional/multi-clause cue (`/wait until Yulia arrives`, `/wait 2h or until someone knocks`, `/wait 20m after the 5pm bell`) returns `kind="fallback"` (`minutes=None`), letting the Phase 5 World Clerk estimate elapsed time.

### 5. Phase 2/4 Ignores `pre_turn.subtext_interpretation` (`narrator_directive` Threading) & `zone4_ephemeral.py` Budget
- **Trap A:** `phase1_to_3.py:566` (`resolve_phase2_turn_context`) and `phase4_stream.py:56, 372` (`_assemble_p4_messages`, `stream_phase4_prose`) pass `ctx.req.narrator_directive`, **not** `ctx.pre_turn.subtext_interpretation`. Updating only `subtext_interpretation` in `_build_narrator_pre_turn` would never reach `<narrator_directive>` in Phase 4! Also, mutating `ctx.req.narrator_directive` directly would leak prompt guidance into `ctx.effective_user_message` if `_validate_and_finalize_user_message` ran afterward.
- **Trap B:** `backend/app/engine/context/zone4_ephemeral.py` is currently **908 LOC** (already over the `800 LOC` guideline in `AGENTS.md`). Adding new logic there would worsen budget pressure and risk `check_code_budgets.py` failure.
- **Mitigation:**
  - Add `effective_narrator_directive: str | None = None` to `TurnExecutionContext` (`turn_exec/types.py`).
  - Populate `ctx.effective_narrator_directive` inside `context_setup.py` after `_validate_and_finalize_user_message` (defaulting to `ctx.req.narrator_directive`, enriched with the exact start → end clock transition when `ctx.locked_wait_minutes` is resolved).
  - Pass `ctx.effective_narrator_directive` to `resolve_phase2_turn_context` (`phase1_to_3.py`), `_assemble_p4_messages` (`phase4_stream.py`), and `stream_phase4_prose` (`phase4_stream.py`). Keep `zone4_ephemeral.py` untouched (`0` LOC added).

### 6. Custom Calendar `(+Xm)` Suffix Stacking & Display Timestamp Handling
- **Trap:** On worlds with non-canonical timestamps (e.g., `"Cycle 42"`), `advance_world_timestamp("Cycle 42", 30)` returns `"Cycle 42 (+30m)"`. Running a second deterministic `/wait 15m` would produce `"Cycle 42 (+30m) (+15m)"`, stacking suffixes indefinitely. Meanwhile, custom-calendar worlds cannot resolve `"until 18:00"` or `"until morning"` deterministically without Clerk interpretation.
- **Mitigation:**
  - Update `advance_world_timestamp()` in `world_clock.py` to fold an existing trailing `(+Nm)` marker cleanly (`"Cycle 42 (+30m)"` + `15m` -> `"Cycle 42 (+45m)"`).
  - On custom calendars, absolute `/wait until <time>` cues return `kind="fallback"` so the Clerk advances the custom calendar freely.
  - On custom calendars with deterministic relative `/wait 2h`, hard-lock `turn_elapsed = locked_wait` (so `campaign_elapsed_minutes`, CARE half-lives, and route ticks stay exact) while preserving a valid Clerk-authored `world_delta.new_world_timestamp` if present (else using folded `advance_world_timestamp`).

### 7. Silent `+24h` Rollover Footgun (`target <= cur`) & US-Locale `<input type="time">` AM/PM Mismatch
- **Trap A:** `_minutes_until()` (`world_clock.py:188-192`) uses `if force_next_day or target <= cur: target += timedelta(days=1)`. If the clock is `14:00` and a user runs `/wait until 14:00` (or leaves a time picker at `14:00` on `Today`), it silently skips **+24 hours** to tomorrow `14:00`.
- **Trap B:** Native `<input type="time">` renders 12-hour AM/PM controls in US-locale browsers even though CyberCantina's World Clock and Schedule editors use 24-hour `HH:MM`. Users frequently pick `08:00 AM` intending `20:00` (or vice versa).
- **Mitigation:**
  - In `parse_wait_interval_minutes`, if a bare clock target (`14:00`, `2pm`, `morning`) equals `current_timestamp`'s time of day (`delta == 0`) without an explicit `tomorrow` / date prefix, return `kind="invalid"` (`WaitValidationError` -> `422` `"Target time matches the current clock. Add 'tomorrow' or pick a later time."`) instead of silently skipping 24 hours.
  - In the Custom `Until time` UI, pair `<input type="time">` with explicit `Today` / `Tomorrow` / `+2d` quick chips and a bounded `<input type="date">` (`min=currentDate`, `max=currentDate+30d`, matching `AppointmentsSection.tsx`), a live **24-hour** canonical target readout (`→ YYYY-MM-DD HH:MM (+Xh Ym)`), and disable submit when `delta <= 0` with an inline `"Use Tomorrow"` helper button.

### 8. Stale Tray Clock After Branch Checkout or Concurrent Turn Completion
- **Trap:** If the player opens the Pass Time tray, switches branches or receives a turn completion updating `worldTimestamp`, and then clicks `Until Morning` or `Custom -> Wait`, a client-computed `durationMinutes` snapshot would advance from the *old* clock instead of the current leaf clock.
- **Mitigation:**
  - Send `targetWorldTimestamp` (`"YYYY-MM-DD HH:MM"`) rather than a pre-subtracted `durationMinutes` for `Until time` and canonical `Until Morning` presets, letting the backend compute `delta = target - parent_turn.world_snapshot.world_timestamp` atomically at turn submission and reject with `WaitValidationError` (`422`) if the target is no longer in the future.
  - Re-anchor/reset the Custom picker's default target whenever `worldTimestamp` changes.

### 9. Swipe, Edit-Last-Turn, `LiveStreamState`, and Existing Narrator Test Parity
- **Trap A:** `useTurnEditAndActions.ts:buildReplayOptions` (`L204-221`) uses `inferNarratorTurnOptions(turn)` (`chatStageHelpers.ts:130-145`) to reconstruct `durationMinutes` for swiping/retrying. Swiping a turn whose user message says `[Advance the story: wait until 08:00 (8h 45m)]` or `[Advance the story: wait for 1h 30m]` would lose its duration or misparse if `inferNarratorTurnOptions` only matches `(\d+)\s*minutes?`. Conversely, when editing last turn with modified text (`useTurnSubmission.ts:417` passes `cleanRaw` as `customMessage`), reusing `turn.pre_turn.locked_elapsed_minutes` would wrongly lock the *old* duration onto an edited `/wait` prompt!
- **Trap B:** Overwriting non-empty `req.user_message` on the backend would break callers/tests that supply custom `user_message` (`test_narrator_meta_actor.py:44-57`), and sending an empty `userMessage` from the frontend would leave `LiveStreamState.userMessage` blank while streaming (`useCampaignTurnActions.ts:119`).
- **Mitigation:**
  - In `useTurnEditAndActions.ts:buildReplayOptions`, prefer `turn.pre_turn?.locked_elapsed_minutes ?? narratorOpts.durationMinutes` for replays/swipes; in `useTurnSubmission.ts:417`, keep `inferNarratorTurnOptions(editingTurn, cleanRaw)` free of the old `locked_elapsed_minutes` so edited directives re-parse on the backend.
  - Update `inferNarratorTurnOptions` to extract durations from both legacy (`N minutes`) and human-readable (`1h 30m`, `(8h 45m)`) wait messages, and keep `TurnCard.tsx:391-393` / `TurnPreTurnBadges.tsx:81-82` compatible with `[Advance the story: ...]` messages.
  - On the backend (`context_setup.py`), only synthesize `effective_user_message` when `req.user_message` is empty (preserving caller-supplied `user_message` for existing tests and swipe replays).

### 10. React 18 `Escape` Listener Conflict & `<form>` Enter-Submit Nesting
- **Trap A:** `ChatStage.tsx:307-334` registers a native `document` `keydown` listener that closes `activeTray` on `Escape`. In React 18, calling `e.stopPropagation()` on a synthetic React `onKeyDown` handler inside `PassTimeDrawer` does **not** prevent the native `keydown` event from bubbling to `document`, so pressing `Escape` inside an expanded Custom panel cannot reliably collapse only the sub-panel without `ChatStage` closing the entire tray.
- **Trap B:** `ComposerDrawers` is rendered inside `<form onSubmit={handleSend}>` (`ChatComposer.tsx`). Any `<button>` without `type="button"` or any `<input>` where `Enter` is not intercepted (`e.preventDefault(); e.stopPropagation();`) will submit the main story composer form instead of the Custom wait!
- **Mitigation:**
  - Align `Escape` behavior with `custom_directive` and `DirectorChoicesDrawer`: `Escape` closes the Pass Time tray cleanly via `ChatStage.tsx`, while the `Custom` toggle button expands/collapses the Custom sub-panel.
  - Give every button in `PassTimeDrawer.tsx` explicit `type="button"` and intercept `Enter` on every Custom `<input>` with `e.preventDefault(); e.stopPropagation();` to submit the valid custom wait.

### 11. Off-Screen NPC Movement Interruption Boundary
- **Trap:** Because Phase 4 prose streams *before* Phase 5 ticks off-screen NPC movement (`stage4_movement_gossip.py:446-459`), a `/wait 4h` turn will narrate 4 hours of waiting even if an NPC with a routine/appointment arrives at the player's location at minute 45 (and may even depart before minute 240 if dwell time expires).
- **Mitigation:**
  - Explicitly document this boundary as a Non-Goal in `FRD.md` and in-app/wiki caveats so users do not expect mid-wait early interruption from this feature.

### 12. Code-Size Budgets, Optional Prop Compatibility, Mechanics JSON & Node-Only Vitest
- **Trap:** `ComposerDrawers.tsx` (`278` LOC), `ChatComposer.tsx` (`427` LOC), `useTurnSubmission.ts` (`490` LOC), `context_setup.py` (`636` LOC), `04a-chat-stage-and-arrival.css` (`904 / 1,200` LOC), and `15-responsive.css` (`1,128 / 1,200` LOC — only 72 LOC headroom!) are all tracked by `scripts/check_code_budgets.py`. In addition, 11 existing test files mount `<ChatComposer>` directly, and `mechanics:check` verifies `backend/app/reference/game_mechanics_catalog.json` matches `mechanicsCatalog.ts`.
- **Mitigation:**
  - Extract the Pass Time tray UI into `frontend/src/components/chat/composer/PassTimeDrawer.tsx` and pure date/duration formatting/math into `frontend/src/components/chat/composer/passTimeHelpers.ts`, keeping `ComposerDrawers.tsx` lean.
  - Place Custom picker layout and responsive flex-wrap rules in `04a-chat-stage-and-arrival.css` (`904 / 1,200` LOC) so `15-responsive.css` (`1,128 / 1,200` LOC) needs zero or minimal edits.
  - Keep `worldTimestamp?: string | null` optional on `ChatComposerProps` / `ComposerDrawersProps` and append `targetWorldTimestamp?: string | null` as an optional 5th parameter on `handleInvokeNarrator`, so all 11 existing `<ChatComposer>` test files compile unmodified.
  - Run `node frontend/scripts/export-mechanics-catalog.mjs` immediately after editing `mechanicsCatalog.ts` so `game_mechanics_catalog.json` stays synced for `mechanics:check`.
  - Keep backend helpers under `<= 150` LOC per function, write frontend tests with `ReactDOMServer.renderToStaticMarkup` (zero `node:*` imports), and verify clean-room TypeScript with `npx tsc --typeRoots ./node_modules/@types --noEmit`.
