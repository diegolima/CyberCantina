---
feature: deterministic-wait-and-custom-picker
target_version: 0.92.0
document_type: frd
status: completed
last_updated: 2026-12-07
---

# Feature Requirements Document (FRD)
## Deterministic `/wait` Time Advancement & Narrator Custom Time/Duration Picker

**Status:** Completed (`0.92.0`)

---

## 1. Problem Statement & Motivation

CyberCantina's World Clock drives CARE emotional decay half-lives (`stage4_characters.py`), off-screen NPC routines and appointments (`stage4_movement_gossip.py`), and physical stance staleness resets (`physical.py`). Today, the in-app Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`) already states that `/wait` advances the World Clock deterministically, **but three gaps break that promise in practice**:

1. **Explicit wait durations are dropped before Phase 5:** `TurnSubmitRequest.duration_minutes` (`backend/app/schemas/turn/records_and_requests.py`) is used to assemble Phase 1/4 prompts (`phase1_to_3.py`), then discarded before Phase 5 (`phase5_dispatch.py`). Phase 5 Stage 2 (`stage2_clock_reveals_props.py`) only enforces a `min_travel_minutes` floor for map travel; for `/wait`, the Clerk LLM still controls `elapsed_minutes` and `new_world_timestamp`, leading to arithmetic drift, midnight rollover errors, and missed NPC routine/appointment windows.
2. **Fragile, split `/wait` parsing:** Parsing is currently split across three inconsistent places:
   - Frontend `parseWaitSlashDurationMinutes` (`frontend/src/components/chat/stage/chatStageHelpers.ts`) checks `arg.endsWith("m")` and runs `parseInt(arg, 10)`, silently turning `/wait 1h 30m` into `1` minute, sending negative numbers that fail `ge=1` validation, and ignoring days or clock targets (`until 18:00`, `until 5pm`, `until dawn`).
   - Backend `context_setup.py` scans synthetic `[Advance the story: ...]` messages with an ad-hoc `\d+ minute` regex.
   - Backend `world_clock.py:extract_time_hint_minutes` is only used by the offline heuristic fallback (`heuristics.py`), not live turns.
3. **Pass Time tray lacks a custom selector:** `PASS_TIME_DURATION_PRESETS` (`frontend/src/components/chat/composer/composerHelpers.ts`) jumps from `4 hours` directly to `Until Morning` (`"wait until dawn / morning"`), giving players no UI way to wait until a specific NPC Routine/Appointment `HH:MM` or an arbitrary custom interval without typing raw `/wait` commands.

---

## 2. Goals & Non-Goals

### Goals
1. **Single-Source Backend `/wait` Parser:** Parse anchored duration spans and anchored target times in `backend/app/engine/world_clock.py` (`parse_wait_interval_minutes`), falling back to the Phase 5 World Clerk whenever the cue is conditional, narrative, or ambiguous.
2. **Pre-Phase-4 Resolution & Hard-Locked Phase 5 Clock:** Resolve deterministic wait minutes and target timestamps before Phase 4 so Narrator prose knows the exact start → end clock transition, persist `locked_elapsed_minutes` on `PreTurnAnalysis` (for `retry_turn_phase5`, swipes, and edit-last-turn parity), and hard-lock `stage2_clock_reveals_props.py` (overriding both `elapsed_minutes` and `new_world_timestamp` on canonical clocks).
3. **Custom Calendar Gracefulness:** On worlds with non-canonical (`non-YYYY-MM-DD HH:MM`) timestamps, deterministic relative `/wait` spans still lock `turn_elapsed` and `campaign_elapsed_minutes` (for CARE decay and routes) while keeping display timestamps clean and allowing Clerk fallback for absolute time-of-day cues.
4. **Narrator Pass Time Tray `Custom` Selector:** Upgrade the Pass Time drawer (`PassTimeDrawer.tsx`) with a compact **`Custom`** toggle offering **`Until time`** (time picker + day chips + date input + live 24-hour preview) and **`Duration`** (Days / Hours / Minutes inputs + live preview), plus deterministic `Until Morning` (`08:00`) on canonical clocks.
5. **Readable Turn Messages & Codex Sync:** Format synthetic wait messages cleanly (`wait for 1h 30m`, `wait until 08:00 (8h 45m)`) and keep `mechanicsCatalog.ts`, `backend/app/reference/game_mechanics_catalog.json`, and wiki docs aligned.

### Non-Goals
- **Mid-wait off-screen NPC interruption:** Phase 4 Narrator prose streams *before* Phase 5 ticks off-screen NPC movement (`stage4_movement_gossip.py`). Pausing a `/wait 4h` turn midway if an NPC arrives at minute 45 is a separate architectural initiative and out of scope here.
- **Skipping the Phase 5 World Clerk on `/wait`:** The World Clerk still runs on `/wait` turns to update `scene_flags` and detect any notable environmental shift; only the clock advancement is locked.
- **Unbounded natural-language calendar reasoning:** Complex or relative-calendar phrases (e.g., `"until the third bell after market day"`, `"until Yulia returns"`, `"2h or until someone knocks"`) remain delegated to the Clerk LLM.

---

## 3. Backend Deterministic `/wait` Parsing & Clock Lock Specification

### 3.1 Anchored `/wait` Parser (`backend/app/engine/world_clock.py`)

Add a dedicated `parse_wait_interval_minutes(raw_arg: str, current_timestamp: str | None) -> WaitParseResult` helper (using strictly anchored linear-time regexes with no overlapping quantifiers to stay `py/polynomial-redos`-safe) and a curated `WaitValidationError(ValueError)` exception carrying `user_message: str`.

`WaitParseResult` carries:
- `kind`: `"relative" | "absolute" | "fallback" | "invalid"`
- `minutes: int | None` (bounded within `1..MAX_TURN_ELAPSED_MINUTES_SANITY`, i.e. `1..43200` when resolved)
- `target_timestamp: str | None` (canonical `YYYY-MM-DD HH:MM` when `current_timestamp` is parseable and `minutes` is resolved)
- `error_message: str | None` (curated validation detail when `kind == "invalid"`)

Before matching, strip an optional leading `"wait"` or `"wait for"` prefix so `/wait 1h 30m`, `narrator_directive="wait 1h 30m"`, and unwrapped `[Advance the story: wait for 1h 30m]` directives parse identically.

#### Supported Anchored Formats
1. **Anchored Relative Durations** (work on both canonical and custom calendars; optional leading `for`, `about`, `around`, `roughly`):
   - Single and compound numeric spans: `30m`, `45 min`, `2h`, `1.5h`, `1h 30m`, `2h15m`, `1d 4h`, `2 days`, `1 week`, `1w 2d 3h 15m` (fractional hours/days supported cleanly when positive; converted and rounded to integer minutes).
   - Fixed idiomatic & number-word spans: `half an hour` / `half hour` (`30m`), `quarter hour` / `a quarter of an hour` (`15m`), `an hour` / `one hour` (`60m`), `a couple of hours` / `couple hours` (`120m`), and exact number words (`one`..`twelve`) + unit (e.g., `three hours` -> `180m`, `two days` -> `2880m`).
2. **Anchored Absolute Targets** (canonical `YYYY-MM-DD HH:MM` clocks only; custom calendars return `fallback` so the Clerk decides):
   - Optional leading `until`, `till`, `til`, `to`, `by` (plus optional `the`).
   - Full canonical timestamp: `YYYY-MM-DD HH:MM` (or `YYYY-MM-DDTHH:MM`).
   - Optional `tomorrow` / `next day` prefix + time: `tomorrow 08:00`, `tomorrow 5pm`, `tomorrow morning`, `tomorrow dawn`.
   - 24-hour clock: `HH:MM` (e.g., `18:00`, `05:30`).
   - 12-hour clock: `H(:MM) am/pm` or `H o'clock` (e.g., `5pm`, `5:30 p.m.`, `12am`, `7 o'clock` picks next occurrence).
   - Named times of day (`dawn`/`sunrise` = `06:00`, `morning` = `08:00`, `noon`/`midday` = `12:00`, `afternoon` = `15:00`, `dusk`/`sunset` = `18:30`, `evening` = `19:00`, `night` = `22:00`, `midnight` = `00:00`).
   - Overnight phrases: `overnight`, `through the night`, `all night` -> next `08:00`.
3. **Strict Clerk Fallback (`kind = "fallback"`):**
   - Vague/non-numeric quantifiers (`a few`, `several`, `a moment`, `a few moments`, `a while`, `a bit`) and any input containing extra narrative/conditional clauses or unanchored text (e.g., `/wait until Yulia arrives`, `/wait 2h or until someone knocks`, `/wait 20m after the 5pm bell`, empty `/wait`) **must not** partially match an embedded number or clock token; they return `kind = "fallback"` (`minutes = None`) and let the Phase 5 World Clerk estimate elapsed time.
4. **Bounds & Zero-Delta Rules (`kind = "invalid"` -> `WaitValidationError` / HTTP `422`):**
   - Explicit zero or negative numeric spans (e.g., `/wait 0m`, `/wait -10m`) or spans exceeding `MAX_TURN_ELAPSED_MINUTES_SANITY` (`43,200` minutes / 30 days) return `invalid` with a curated message.
   - Explicit absolute target equal to `current_timestamp` (e.g., `/wait until 14:00` when clock is `14:00`, without `tomorrow`) returns `invalid` (`"Target time matches the current clock. Add 'tomorrow' or pick a later time."`) instead of silently advancing +24 hours.
   - Explicit full `YYYY-MM-DD HH:MM` in the past or `> +43,200` minutes ahead returns `invalid` with a curated message.

### 3.2 API & Schema Contracts

- **`TurnSubmitRequest`** (`backend/app/schemas/turn/records_and_requests.py`) and **`TurnSubmitOptions`** (`frontend/src/types/turn.ts`):
  - Keep `duration_minutes: int | None = Field(default=None, ge=1, le=MAX_TURN_ELAPSED_MINUTES_SANITY, ...)`.
  - Add `target_world_timestamp: str | None = Field(default=None, max_length=32, description="Optional explicit target canonical timestamp ('YYYY-MM-DD HH:MM') when narrative_mode is 'advance'.")`.
  - Validate in `context_setup.py` (raising `WaitValidationError`):
    - `target_world_timestamp` is only allowed when `narrative_mode == "advance"`.
    - Cannot supply both `duration_minutes` and `target_world_timestamp` in the same request.
    - Requires a parseable canonical `parent_turn.world_snapshot.world_timestamp` (else `"Target timestamp requires a canonical YYYY-MM-DD HH:MM world clock."`).
    - Target must be strictly after `parent_timestamp` (`delta >= 1`) and `<= MAX_TURN_ELAPSED_MINUTES_SANITY` (`delta <= 43_200`).
  - **SSE & Sync Error Surfacing (`turn_exec/types.py`, `turn_streaming.py`):**
    - `format_sse_error_event` catches `WaitValidationError` and emits `exc.user_message` in the SSE `error` frame (never replacing it with the generic `"Invalid turn or party command request."` message and never leaking raw exception strings).
    - `submit_campaign_turn_sync` catches `WaitValidationError` and raises `HTTPException(status_code=422, detail=exc.user_message)`.
- **`PreTurnAnalysis`** (`backend/app/schemas/turn/pre_turn.py` and `frontend/src/types/mechanics.ts`):
  - Add `locked_elapsed_minutes: int | None = Field(default=None, ge=1, le=MAX_TURN_ELAPSED_MINUTES_SANITY, description="Deterministic elapsed minutes locked before Phase 4 (e.g. explicit /wait duration or target time).")` with `default=None` so all legacy persisted turns deserialize cleanly.

### 3.3 Phase 1–4 & Phase 5 Pipeline Invariants

1. **Pre-Phase-4 Resolution (`context_setup.py`, `turn_exec/types.py`, `phase1_to_3.py`, `phase4_stream.py`):**
   - Add `locked_wait_minutes: int | None = None`, `locked_wait_target_timestamp: str | None = None`, and `effective_narrator_directive: str | None = None` to `TurnExecutionContext`.
   - Resolve `locked_wait_minutes` and `locked_wait_target_timestamp` from:
     1. `req.target_world_timestamp` (computed against `parent_turn.world_snapshot.world_timestamp`), else
     2. `req.duration_minutes`, else
     3. `parse_wait_interval_minutes(raw_wait_arg, parent_timestamp)` when `narrative_mode == "advance"` (handling both explicit `narrator_directive` and `[Advance the story: ...]` messages).
   - Set `ctx.effective_narrator_directive` (defaulting to `ctx.req.narrator_directive`; when `locked_wait_minutes` is resolved, enrich it with the exact start → end clock & time-of-day transition: e.g., `"Depict the passage of time (4h): clock advances from 2094-11-14 23:15 (Saturday, night) to 2094-11-15 03:15 (Sunday, late night)."` on canonical clocks, or `"Depict the passage of time (4h)."` on custom calendars).
   - Thread `ctx.effective_narrator_directive` into `resolve_phase2_turn_context` (`phase1_to_3.py`), `_assemble_p4_messages` (`phase4_stream.py`), and `stream_phase4_prose` (`phase4_stream.py`), keeping `zone4_ephemeral.py` untouched (`0` LOC added).
   - Store `locked_elapsed_minutes=ctx.locked_wait_minutes` on `ctx.pre_turn` inside `_build_narrator_pre_turn` (`phase1_to_3.py`).
   - Only synthesize `effective_user_message` when `req.user_message` is empty (preserving caller-supplied `user_message` for existing callers/tests and swipe replays). When synthesizing from `duration_minutes` or `target_world_timestamp`, format readable labels (`[Advance the story: wait for 1h 30m]`, `[Advance the story: wait until 08:00 (8h 45m)]`) rather than raw minute totals (`wait for 525 minutes`).
2. **Phase 5 World Clerk Prompt & Stage 2 Hard Lock (`stage0_dispatch.py`, `stage2_clock_reveals_props.py`, `heuristics.py`):**
   - In `stage0_dispatch.py`, when `ctx.completed_turn.pre_turn.locked_elapsed_minutes` is set, include a clear line in `world_user_prompt`:
     `Locked Elapsed Time (deterministic /wait): <N> minutes (End Clock: <target_ts>). Do not alter elapsed time; evaluate only scene_flags and notable_event_summary.`
   - In `stage2_clock_reveals_props.py`, read `locked_wait = ctx.completed_turn.pre_turn.locked_elapsed_minutes`:
     - When `locked_wait is not None`:
       - If `parse_world_timestamp(ctx.current_timestamp)` is canonical: hard-lock `turn_elapsed = max(locked_wait, ctx.min_travel_minutes)` and `new_timestamp = advance_world_timestamp(ctx.current_timestamp, turn_elapsed)` (completely overriding any `world_delta.elapsed_minutes` or `world_delta.new_world_timestamp` emitted by the Clerk LLM).
       - If `ctx.current_timestamp` is a custom calendar (`parse_world_timestamp(...) is None`): hard-lock `turn_elapsed = max(locked_wait, ctx.min_travel_minutes)` so `campaign_elapsed_minutes`, CARE half-lives, and off-screen route timers advance deterministically; for display `new_timestamp`, honor a valid non-empty `world_delta.new_world_timestamp` if the Clerk supplied one, otherwise advance via `advance_world_timestamp` without stacking repeated `(+Xm)` suffixes (e.g., `"Cycle 42 (+30m)"` + `15m` -> `"Cycle 42 (+45m)"`).
     - In `heuristics.py`, when `pre_turn.locked_elapsed_minutes` is set, emit that exact `elapsed_minutes` (and `new_world_timestamp` on canonical clocks) directly.
   - Because `locked_elapsed_minutes` is persisted on `TurnNodeRecord.pre_turn`, `retry_turn_phase5` (`phase5_dispatch.py`) automatically enforces the exact same clock lock without needing `TurnSubmitRequest`.

---

## 4. Frontend Narrator Pass Time Tray (`Custom` Selector) Specification

### 4.1 Pass Time Drawer Layout (`PassTimeDrawer.tsx` + `passTimeHelpers.ts`)

1. **Quick Presets Row:**
   - Keep `5 min`, `15 min`, `30 min`, `1 hour`, `4 hours`, and `Until Morning`.
   - On canonical `YYYY-MM-DD HH:MM` clocks, `Until Morning` resolves deterministically to the next `08:00` via `targetWorldTimestamp` (displaying `"wait until 08:00 (Xh Ym)"`, with tooltip showing exact target timestamp and duration). On custom calendars, `Until Morning` falls back to `directive: "wait until morning"` for the Clerk.
   - Add a **`Custom`** toggle button (`type="button"`, `aria-expanded`) at the end of the preset row.
2. **Expanded `Custom` Panel:**
   - Compact segmented mode switch: **`Until time`** | **`Duration`**.
   - Default mode: **`Until time`** when `isWorldClockParseable(worldTimestamp)` is true; **`Duration`** (with `Until time` disabled and tooltip `"Requires a YYYY-MM-DD HH:MM world clock"`) on custom calendars.
   - **`Until time` Mode:**
     - Quick day chips (`Today`, `Tomorrow`, `+2d`, matching `QUICK_DATE_OFFSETS` in `AppointmentsSection.tsx`) paired with a native `<input type="date">` (`min=currentDate`, `max=currentDate+30d`) alongside `<input type="time">` (dark `color-scheme` styling), initialized to the next whole hour after `worldTimestamp` (auto-selecting `Tomorrow` if rolling past `23:59`).
     - Live 24-hour canonical readout right alongside the confirm button: `→ YYYY-MM-DD HH:MM (+Xh Ym)` so US-locale 12-hour AM/PM browser pickers can never cause silent 12-hour mistakes.
     - Validation: if computed `delta <= 0`, disable **Wait** and show a helpful inline hint (`"Target time has already passed today"` with a 1-click `"Use Tomorrow"` `type="button"` helper); if `delta > 43200`, show `"Maximum wait is 30 days"`.
   - **`Duration` Mode:**
     - Compact numeric inputs for `Days` (`0..30`), `Hours` (`0..23`), `Minutes` (`0..59`), initialized to a sensible default (e.g., `0d 1h 0m`).
     - Live total readout (`+1h 30m`, plus `→ YYYY-MM-DD HH:MM` when canonical clock is available).
     - Validation: require total `1 <= totalMinutes <= 43200`.
   - **Form Nesting, Keyboard & Ergonomics:**
     - Because `ComposerDrawers` mounts inside `<form onSubmit={handleSend}>` in `ChatComposer`, every button in `PassTimeDrawer.tsx` must have `type="button"`, and every `<input>` inside the Custom panel must handle `Enter` with `e.preventDefault(); e.stopPropagation();` to submit the valid custom wait instead of triggering `handleSend`.
     - `Escape` closes the Pass Time tray cleanly via `ChatStage.tsx`'s global `keydown` handler (consistent with `custom_directive` and `DirectorChoicesDrawer`), while the `Custom` toggle button expands/collapses the Custom sub-panel.
     - Layout wraps cleanly on mobile (`620px`/`820px` breakpoints).
3. **Re-anchoring on Clock Updates:**
   - Whenever `worldTimestamp` changes (turn completes, branch checkout, swipe), re-initialize/re-validate the Custom panel defaults so stale timestamps are never submitted; backend additionally computes final delta against the true `parent_turn.world_snapshot.world_timestamp`.

### 4.2 Typed `/wait` Submission & Swipe/Edit Parity

- Remove client-side numeric parsing (`parseWaitSlashDurationMinutes`) from `useTurnSubmission.ts` and `chatStageHelpers.ts`: send `narrativeMode: "advance"`, `narratorDirective: arg || "a few moments"`, `durationMinutes: null`, and readable non-empty `userMessage` (`[Advance the story: ...]`) so `LiveStreamState.userMessage` displays immediately while streaming and the backend handles all parsing uniformly.
- Format synthetic wait messages cleanly in `useTurnSubmission.ts` and backend `context_setup.py` (e.g., `formatWaitDurationLabel(minutes)` -> `1h 30m` instead of `90 minutes` / `525 minutes`).
- Update `useTurnEditAndActions.ts:buildReplayOptions` and `chatStageHelpers.ts:inferNarratorTurnOptions`:
  - When swiping/retrying an existing narrator `advance` turn (no `customMessage`), pass `durationMinutes: turn.pre_turn.locked_elapsed_minutes` when present so `[Advance the story: wait until 08:00 (8h 45m)]` never loses its deterministic lock on swipe.
  - When editing last turn (`customMessage` supplied in `useTurnSubmission.ts:417`), do **not** carry over the old `locked_elapsed_minutes`; let the backend re-parse the edited directive cleanly.
  - Ensure `inferNarratorTurnOptions` recognizes both legacy (`N minutes`) and human-readable (`1h 30m`, `wait until HH:MM (Xh Ym)`) forms, and ensure `TurnCard.tsx` / `TurnPreTurnBadges.tsx` continue matching `[Advance the story: ...]` wait badges.

---

## 5. Documentation & In-App Codex Sync

- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-narrator-clock`) and regenerate `backend/app/reference/game_mechanics_catalog.json` via `node frontend/scripts/export-mechanics-catalog.mjs` so `npm --prefix frontend run mechanics:check` passes.
- Document compound `/wait` spans (`30m`, `1h 30m`, `2d`), target times (`until 18:00`, `until 5pm`, `until dawn`, `tomorrow 08:00`), Clerk fallback for narrative cues (`until Yulia arrives`), and the Pass Time tray's `Custom` time/duration selector.
- Plan `../cybercantina-wiki` updates (applied at merge time):
  - `Playing-Directing-and-Mechanics.md`
  - `First-Campaign-and-Interface-Tour.md`
