---
feature: schedule-category-import
target_version: 0.111.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Review — Per-Category Schedule Import

**Status:** Completed (`0.111.0`)  
**Builds On:**
- [FRD.md](./FRD.md)
- [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Tight CI File-Size Budgets (`<= 800 LOC` TS/TSX, `<= 900 LOC` CSS)
- **Trap:** Several target files sit close to the CI budget enforced by `scripts/check_code_budgets.py`:
  - `frontend/src/components/party/ScheduleEditor.tsx`: **787 / 800 LOC** (only **13 lines** of headroom!).
  - `frontend/src/components/inspector/AddCampaignCharacterModal.tsx`: **701 / 800 LOC** (99 lines of headroom).
  - `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx`: **683 / 800 LOC** (117 lines of headroom).
  - `frontend/src/styles/06b-map-links-stance-and-schedule.css`: **740 / 900 LOC** vs. `13f-clock-routines.css` at **592 / 900 LOC**.
- **Mitigation:**
  - Isolate all pure source-collection, Player-Mode visibility filtering, appointment sanitization/deduplication, and preview-summary formatting into **`frontend/src/utils/scheduleImportHelpers.ts`** (`<= 350 LOC`).
  - Isolate the anchored picker UI, keyboard/outside-click handling, and grouped appointment list into **`frontend/src/components/party/ScheduleImportPopover.tsx`** (`<= 350 LOC`).
  - Extract the Routine section into **`frontend/src/components/party/ScheduleRoutineSection.tsx`** (`<= 140 LOC`, moving `ScheduleEditor.tsx` lines 580–644 and adding `"Suggest"` + `ScheduleImportPopover`) so `ScheduleEditor.tsx` drops well below `760 LOC` and stays cleanly under the `800 LOC` ceiling.
  - Place new popover & notice CSS rules in **`frontend/src/styles/13f-clock-routines.css`** (plenty of headroom below 900 LOC), reusing `.ui-popover`, `.ui-pill`, and semantic `--*` tokens from `00-tokens.css` & `02-primitives.css`.

### 2. Player-Mode Spoiler Boundary (`__secret__`, `allowedLocations`), Self-Exclusion & Player Party Exclusion
- **Trap 1 (Source-side leak):** A character whose `movement_plan` has *only* `SECRET_ROUTINE_LOCATION_SENTINEL` (`"__secret__"`) stops—or stops in locations outside `playerReachableIds`—must **never** appear in the `Import` source list when `!unlockLore`. Listing them exposes that the NPC has a hidden schedule and yields zero copyable stops.
- **Trap 2 (Target-side silent overwrite):** Checking `visibleEntries.length === 0` on the *target* would let a Player-Mode user import over hidden GM-authored stops and discard them on Save.
- **Trap 3 (`unitKind` mismatch & Player Party leak):** `ScheduleEditorProps.unitKind` uses `"solo" | "party"` (not `"character" | "party"`), and `WorldStateSnapshot.parties` contains the Player Party (`member_ids.includes(USER_PARTY_MEMBER_ID)`). Using `"character"` on `ScheduleCopySource` breaks self-exclusion (`source.unitKind === unitKind`), and forgetting to filter out `USER_PARTY_MEMBER_ID` surfaces the Player Party as a source.
- **Mitigation:**
  - Define `ScheduleCopySource.unitKind: "solo" | "party"` and `plan: Partial<Pick<MovementPlan, "appointments" | "routine_entries" | "route_stops" | "target_location_ids" | "loop">> | null` so self-exclusion (`source.unitKind === unitKind && source.unitId === unitId`) is type-safe and Step 3 `DraftStartingRoutine` sources fit cleanly without dummy fields.
  - Filter out any party where `party.member_ids.includes(USER_PARTY_MEMBER_ID)` inside `buildCampaignScheduleCopySources`.
  - Filter source stops through `isVisibleLocation(locId)` (`!isSecretRoutineLocationId(locId) && (!allowedLocationIds || allowedLocationIds.has(locId))`) *before* deciding whether a source is eligible for a category.
  - Gate target emptiness strictly on raw array length (`appointments.length`, `routineEntries.length === 0`, `routeStops.length === 0`), which includes `"__secret__"` sentinels.
  - Note: Backend `mask_movement_plan_for_player` already redacts unrevealed stops in campaign bundles; client-side filtering against `playerReachableIds` provides defense-in-depth (and covers `AddCampaignCharacterModal` / `draftMode` consistently).

### 3. Appointment Validation, Fresh IDs, Duplicate Timestamps & 24-Cap
- **Trap:** Copying raw `AppointmentEntry` objects breaks multiple invariants in `frontend/src/utils/appointmentHelpers.ts`:
  - `arrived_at != null` makes the recipient appear `"At venue"` before traveling.
  - Past timestamps (`scheduled_arrival_at <= worldTimestamp`) trip `getAppointmentValidationError` and backend `422` validation—including inside `AddCampaignCharacterModal` (`draftMode = true`), which passes the live campaign `worldTimestamp` (`bundle.current_world_snapshot.world_timestamp`) and submits to the backend.
  - Reusing `appt.id` across two characters causes React key / active-appointment ID collisions.
  - Importing an appointment at a timestamp the target already has triggers `findDuplicateAppointmentIndexes` validation errors.
  - Exceeding `MAX_APPOINTMENTS_PER_UNIT` (`24`) hits backend schema bounds.
- **Mitigation:**
  - In `scheduleImportHelpers.ts`, filter candidate appointments to `!a.arrived_at && isVisible && isStrictlyFutureIfClockParseable(a.scheduled_arrival_at, worldTimestamp)` whenever `parseWorldTimestamp(worldTimestamp)` is non-null (regardless of `draftMode`).
  - Canonicalize timestamps via `formatUtcTimestamp(parseWorldTimestamp(ts))` (matching `findDuplicateAppointmentIndexes` in `appointmentHelpers.ts`) to flag `"Already scheduled"` rows on the target and deduplicate both against existing rows and within `All (N)`.
  - Mint fresh IDs (`appt_imp_${Date.now().toString(36)}_${idx}_${seq}`), reset `arrived_at: null`, clamp to `MAX_APPOINTMENTS_PER_UNIT - target.length`, and sort with `sortAppointments`.
  - Hide the Appointments `Import` trigger unless `totalImportableCount > 0` across all sources; once shown, list every source with `>= 1` valid upcoming visible appointment (marking conflicting rows `"Already scheduled"` and showing `All (N)` when `>= 2` non-conflicting rows exist).
  - Return `{ entries, skippedReasons }` from every import helper and clear `importNotice` on `currentIdentity` change, Discard, Save, Suggest, subsequent import, or manual dismiss.

### 4. Route Loop Validity & Runtime Flag Scrubbing
- **Trap:** Copying `loop: true` from a 2-stop Route where one stop was `"__secret__"` (filtered out in Player Mode) leaves a 1-stop Route with `loop: true`, violating the `distinctLocationsCount >= 2` invariant. Copying `depart_next_turn` could cause an unintended immediate departure.
- **Mitigation:** Recompute `new Set(copiedStops.map((s) => s.location_id)).size >= 2` after filtering visible stops and coerce `loop = Boolean(sourceLoop && distinctCount >= 2)`. Explicitly avoid copying `depart_next_turn` (keeping `false`) and never touch `unit_speed_modifier`, `known_secret_links`, or `bypass_blocked_links`.

### 5. Popover Clipping, `.ui-popover` Overflow & Stacking Context Inside Scrollable Modals (`frontend/AGENTS.md` §2)
- **Trap:** `.schedule-section` cards sit vertically inside `overflow-y: auto` containers (`WorldInspectorModal`, `PartyManagementModal`, `AddCampaignCharacterModal`, `NewCampaignModal`). A left-anchored popover overflows the right edge of narrow drawers, and a popover inside section 0 (Appointments), section 1 (Routine), or a New Campaign Step 3 row can render behind subsequent sibling elements without stacking elevation. Additionally, `.ui-popover` (`02-primitives.css:234`) sets `overflow: hidden;`, so putting `overflow-y: auto` on the outer `.schedule-import-popover` fights `.ui-popover` and scrolls the header away.
- **Mitigation:**
  - Anchor the popover right-aligned (`right: 0; left: auto;`) relative to `.schedule-import-anchor` (`position: relative; display: inline-flex;`) with `max-width: min(340px, calc(100vw - 36px))`. Keep `.ui-popover` outer container `overflow: hidden` with a pinned `.schedule-import-header`, and place `max-height: 260px; overflow-y: auto;` on the inner `.schedule-import-list` container.
  - Toggle `.has-active-popover` (`position: relative; z-index: 100;`) on the active `.schedule-section` **and** on the New Campaign Step 3 solo row, draft NPC party card, and `NewCampaignNpcPartyBuilder` routine container whenever its import popover is open.
  - Ensure `npm --prefix frontend run css:audit` passes with zero orphan classes or `!important` rules.

### 6. React `exhaustive-deps` & Global Outside-Click / Escape Listeners (`frontend/AGENTS.md` §7)
- **Trap:** Binding `document` `mousedown` and `keydown` listeners inside `ScheduleImportPopover` with unmemoized callbacks or unstable state objects causes listener churn or stale closures.
- **Mitigation:** Keep `open` state inside `ScheduleImportPopover` (or pass primitive `isOpen` + `useCallback`-stabilized `onClose`), destructure primitives before `useEffect`, and close cleanly on `Escape`, outside `mousedown`, or selection.

### 7. New Campaign Step 3 Spawn Pool & Builder Consistency
- **Trap:** In `NewCampaignPartiesStep.tsx`, routines are restricted to `availableSpawnLocations` (the spoiler-safe starting pool `{startLoc} | is_character_starting_location`). Also, `charRoutines` may still hold stale entries for characters moved into Player/NPC parties, `NewCampaignPartiesStep.tsx` uses a separate `openRoutineKey` accordion state and `routineSpeedDrafts` map, and `NewCampaignNpcPartyBuilder.tsx` edits an in-progress draft party that isn't yet in `draftNpcParties`.
- **Mitigation:**
  - Build Step 3 `copySources` strictly from `soloCharacters` (via `charRoutines`, ignoring stale entries for characters in parties) plus `draftNpcParties` (via `party.routine`) with non-empty routines, and pass `copySources` to `NewCampaignNpcPartyBuilder` (`unitKind="party" unitId="__npc_builder__"`) as well.
  - Filter imported entries against `availableSpawnLocations` IDs for safety, preserve the target's own `unit_speed_modifier`, clear any stale `suggestErrors`/`suggestRationales` via `onClearSuggestUiKey`, and open the target's `RoutineStopsEditor` (`onSetOpenRoutineKey(...)`) upon import.

### 8. Exact Existing Test Assertions, `CampaignStateBundle` Shapes & Node-Only Vitest Constraints
- **Trap:** Grounded `rg` inspection shows exact assertions on `"AI Suggest"` in `frontend/src/components/__tests__/narrativeRoutinesUi.test.tsx:639,654`, `"New Route on Map"` in `frontend/src/components/__tests__/midCampaignAddCharacterUi.test.tsx:333`, and `('AI Suggest')` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts:1306`. Additionally, `CampaignStateBundle` exposes `current_world_snapshot.parties` (not `world_state?.parties`), Vitest runs in Node without `jsdom` or `@types/node`, and CI runs `npx tsc --typeRoots ./node_modules/@types --noEmit`.
- **Mitigation:**
  - Update `narrativeRoutinesUi.test.tsx`, `midCampaignAddCharacterUi.test.tsx`, and `mechanicsCatalog.ts` directly in Stage 5.
  - Use exact `bundle.current_world_snapshot?.parties` in `AddCampaignCharacterModal.tsx` and direct `characterRecords`/`characterStates`/`campaignCharacters`/`parties` props in `WorldInspectorModal.tsx`.
  - Support an optional `defaultOpen?: boolean` prop on `ScheduleImportPopover` so Node-only Vitest SSR tests (`ReactDOMServer.renderToStaticMarkup`) can deterministically render and assert the open popover DOM without `jsdom` or `node:*` imports.

### 9. Layer Boundaries (`frontend/.dependency-cruiser.cjs`)
- **Mitigation:** Place `ScheduleCopySource` interface in leaf `frontend/src/types/party.ts` (re-exported via `frontend/src/types/index.ts`). Put `scheduleImportHelpers.ts` in `frontend/src/utils/` importing only from `../types` and sibling `./*Helpers`. Keep `ScheduleImportPopover.tsx` inside `frontend/src/components/party/` and pass `copySources` downward as props—never importing upward from `world/` or `newCampaign/` into `party/`.
