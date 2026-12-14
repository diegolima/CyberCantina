---
feature: neuromancer-map-routine-ux
target_version: 0.130.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Neuromancer Proposals, Map Notices & Routine Picker UX Polish

**Status:** Completed (`0.130.0`)  
**Scope:** Frontend UX polish across Workspace/Campaign Neuromancer proposal cards, Map Topology feedback notices, Character/Party Routine filtering, and Out-of-Campaign Location Pickers (no backend schema or API changes required).

---

## 1. Problem Statement

Four focused UX friction points exist across CyberCantina's authoring and campaign UI:

1. **Workspace Neuromancer proposals stay expanded after apply/dismiss:**
   - Inside campaign GM Talk, `GmCodexProposalCard` (`frontend/src/components/chat/GmCodexProposalCard.tsx:88-97`), `GmMovementProposalCard` (`frontend/src/components/chat/GmMovementProposalCard.tsx:262-275`), and `GmChapterProposalCard` (`frontend/src/components/chat/GmChapterProposalCard.tsx:65-70`) automatically collapse when resolved.
   - By contrast, `WorkspaceGmProposalCard` (`frontend/src/components/workspaceGm/WorkspaceGmProposalCard.tsx:84-88`) only syncs `isExpanded` in a `useEffect` keyed on `[proposal.proposal_id]`, so applying or dismissing a proposal leaves the full change list expanded until the drawer is closed and reopened.
   - Additionally, `GmChapterProposalCard` renders its **Open Chapter** button inside `{showBody && ...}` (`GmChapterProposalCard.tsx:351-361`), hiding that quick-jump action as soon as the proposal auto-collapses—unlike `GmCodexResolvedBanner` (**Open Codex**) and `GmMovementResolvedBanner` (**Open Party**).

2. **Map auto-layout & pre-save notices remain pinned after saving (and benign notices never auto-dismiss):**
   - Applying an auto-layout preview in `useTopologyPreviewsAndPersistence.ts:320` sets `statusNotice` to `"Applied auto-layout to current view. Save Map to persist."`.
   - Clicking **Save Map** inside `SpatialTopologyView` replaces it with `"Map saved."` (`runMapPersist`, line `497`), which itself has no auto-dismiss timer (`CanvasHtmlOverlays.tsx:410-444`).
   - Worse, when editing a world map in `WorldInspectorBaseAndMapTabs.tsx:396-413` (`isControlledExternally = true`), saving via the outer **Save World** modal footer updates `hasUnsavedChanges` (`effectiveDirty`) to `false` without invoking `runMapPersist`, leaving `"Applied auto-layout to current view. Save Map to persist."` open until manually dismissed.

3. **No quick Weekdays / Weekends filter for character routines:**
   - Characters and NPC parties can have dense multi-stop routines mixing `Every Day`, `Weekdays`, `Weekends`, and `Custom` day selections (`RoutineStopsEditor.tsx`), yet `RoutineStopsEditor` always shows a single unfilterable list.
   - Read-only routine chips in `PartyPlanSummary.tsx:122-140` also omit `days_of_week` tags, making weekday vs. weekend differences invisible at a glance in Party Management.

4. **Out-of-campaign routine & starting-location pickers lack container hierarchy and map picker parity:**
   - In campaigns, `ScheduleEditor.tsx:644` passes `onPickLocation` to `RoutineStopsEditor`, opening `MapLocationPickerModal` with search, container drill-down, spatial preview, and travel-time leg estimates.
   - Outside campaigns, `CharacterDefaultRoutineSection.tsx:340-360` omits `onPickLocation` even though `linkedWorld` already includes `locations`, `containers`, and `edges`, forcing users into a flat ungrouped `<select>`—the same flat `<select>` seen in New Campaign Step 3 (`NewCampaignSoloRow.tsx`, `NewCampaignNpcPartyBuilder.tsx`, `NewCampaignPartiesStep.tsx`), `GmMovementProposalCard.tsx`, and the Default Starting Location dropdowns in `CharacterBaseTab.tsx:166-186` and `WorldCastQuickEditor.tsx:309-320`.
   - Furthermore, `RoutineStopsEditor.tsx:249` falls back to `entry.location_id` (displaying raw UUIDs) when a map-picker button renders a removed/stale location ID, instead of `"Unknown / Removed Location"`.

---

## 2. Goals & Non-Goals

### Goals
1. **Neuromancer Proposal Auto-Collapse & Header Parity:** Automatically collapse `WorkspaceGmProposalCard` on all terminal transitions (`applied`, `partially_applied`, `dismissed`) while keeping `pending` (and error-failed apply attempts) expanded, and keep **Open Chapter** accessible in `GmChapterProposalCard`'s collapsed resolved header.
2. **Lifecycle-Aware Map Status Notices:** Automatically clear pre-save map reminder notices whenever `effectiveDirty` transitions `true -> false` (covering both **Save Map** and outer **Save World**), and auto-dismiss benign confirmation/informational notices after `3500ms` while keeping error/blocked-action notices sticky until dismissed or replaced.
3. **Weekday / Weekend Routine Filtering:** Add a compact `All (N)` / `Weekdays (N)` / `Weekends (N)` segmented filter inside `RoutineStopsEditor` (covering both in-campaign and out-of-campaign routine editing) plus compact day tags on read-only `PartyPlanSummary` routine chips.
4. **Map Picker Parity & Immediate-Container Grouping:** Wire `MapLocationPickerModal` into `CharacterDefaultRoutineSection` for full campaign parity, and upgrade `RoutineStopsEditor`'s fallback `<select>` as well as Default Starting Location `<select>` controls (`CharacterBaseTab`, `WorldCastQuickEditor`) to group locations by immediate container with ancestor breadcrumb labels.

### Non-Goals
- Changing backend APIs, Pydantic schemas, SQLite tables, or movement-engine execution rules.
- Filtering or hiding `Route` stops or `Appointments` under the Routine weekday/weekend filter.
- Adding a heavy per-card filter bar inside `PartyPlanSummary` (compact day badges on chips suffice).
- Grouping strictly by L1 (`Building / Landmark`) containers when a room resides directly in an L2–L4 container (immediate container with ancestor breadcrumbs prevents misclassifying District/City-level rooms as ungrouped).

---

## 3. Functional Requirements

### FR-1: Neuromancer Proposal Auto-Collapse & Chapter Header Parity
- **FR-1.1 (`WorkspaceGmProposalCard.tsx`):**
  - Extract pure helper `shouldWorkspaceProposalBeExpanded(status: WorkspaceGmProposal["status"], defaultExpanded?: boolean): boolean` (`defaultExpanded ?? status === "pending"`).
  - Sync `isExpanded` whenever `proposal.proposal_id` or `proposal.status` transitions so that when `proposal.status` becomes `"applied"`, `"partially_applied"`, or `"dismissed"`, `isExpanded` automatically resets to `false` (unless `defaultExpanded` was explicitly passed as `true` for that resolved card).
  - While `proposal.status === "pending"` (including when `onApply` / `onDismiss` fails and sets `errorMessage` without changing status), keep the card expanded (`showBody = true`) so users can inspect errors and retry.
  - Collapsed resolved header continues to display `Applied (X/Y)` / `Partially Applied (X/Y)` / `Dismissed`, the `CoW copy` pill (`!showBody && hasCowCopy`), and the expand/collapse chevron toggle.
- **FR-1.2 (`GmChapterProposalCard.tsx`):**
  - Whenever `!isPending && onOpenChapter` (covering both `"confirmed"` and `"cancelled"` resolved states, since the target chapter exists in Story either way), render the **Open Chapter** button in `.gm-chapter-proposal-header-right` alongside the status pill and collapse chevron.
  - Render the footer **Open Chapter** button only when `isPending` so resolved/expanded cards never show duplicate **Open Chapter** buttons.

### FR-2: Map Status Notice Lifecycle & Dirty-to-Clean Clearing
- **FR-2.1 (Notice Classification & Hook `useTopologyStatusNotice.ts`):**
  - Export `MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS = 3500`, `MapStatusNoticeTone = "reminder" | "confirm" | "error"`, pure classifier `classifyMapStatusNotice(message: string): MapStatusNoticeTone`, and pure transition helper `resolveNoticeOnDirtyTransition(currentNotice: string | null, prevDirty: boolean, nextDirty: boolean): string | null`.
  - Classify all 18 existing map status notices cleanly into three lifecycles:
    1. **`"reminder"`** (actionable pre-save hints; persist while dirty, cleared automatically when `effectiveDirty` transitions `true -> false`, and on Undo / replacement / manual `×`):
       - `"Applied auto-layout to current view. Save Map to persist."` (`useTopologyPreviewsAndPersistence.ts:320`)
       - `"Moved into ..."` (`useTopologyEntityMutations.ts:427`)
       - `"Auto-synced ..."` (`useTopologyMutations.ts:151`)
       - `"Reconciled ..."` (`useTopologyEdgeMutations.ts:161`)
       - `"Added unlinked ..."` (`useTopologyEntityMutations.ts:252,327`)
       - `"Grouped ..."` (`useTopologyEntityMutations.ts:389`)
       - `"Linked ..."` (`useTopologyConnectionMutations.ts:240`)
    2. **`"confirm"`** (benign confirmations & ephemeral link selection; auto-dismiss after `3500ms` with timer reset on new notice and cleanup on unmount; **not** cleared by the `true -> false` dirty transition triggered during the same save tick):
       - `"Map saved."` (`useTopologyPreviewsAndPersistence.ts:497`)
       - `"Reverted last map action."` (`SpatialTopologyView.tsx:289`)
       - `"Selected link ..."` (`CanvasLocationNodes.tsx:633`, `useTopologyPointerDrag.ts:495`)
    3. **`"error"`** (blocked delete/move/convert/link-blocked explanations, slot-conflict notices, and ghost read-only notices; default fallback for any unrecognized/dynamic message): remain sticky until replaced or manually dismissed via `×`.
  - Expose `statusNotice` and a `React.Dispatch<React.SetStateAction<string | null>>`-compatible `setStatusNotice` so existing call sites and `mapTopologyDecomposition.test.tsx` keep exact signature compatibility.
- **FR-2.2 (Outer Save Synchronization):**
  - Watching `effectiveDirty` (`true -> false` via `prevDirtyRef`) inside `useTopologyStatusNotice` (mounted in `SpatialTopologyView`) ensures that saving externally via **Save World** in `WorldInspectorModal` (where `isControlledExternally === true` and `runMapPersist` does not run) clears `"Applied auto-layout to current view. Save Map to persist."` (and any other `"reminder"` notice) immediately on save completion.

### FR-3: Character Routine Quick Weekdays / Weekends Filter & Party Chip Tags
- **FR-3.1 (`scheduleHelpers.ts` Pure Helpers):**
  - Add `RoutineDayFilter = "all" | "weekdays" | "weekends"`.
  - Add `matchesRoutineDayFilter(days: readonly number[] | null | undefined, filter: RoutineDayFilter): boolean`:
    - `"all"` returns `true`.
    - If `normalizeRoutineDays(days) === null` (`Every Day`), return `true` for both `"weekdays"` and `"weekends"`.
    - `"weekdays"` returns `true` iff normalized days include at least one day in `[0, 1, 2, 3, 4]` (Mon–Fri).
    - `"weekends"` returns `true` iff normalized days include at least one day in `[5, 6]` (Sat–Sun).
  - Add `countRoutineDayFilterMatches(entries: readonly RoutineEntry[]): { all: number; weekdays: number; weekends: number; hasDayRestrictedStops: boolean }`.
  - Add `defaultDaysForRoutineFilter(filter: RoutineDayFilter): number[] | null` (`"weekdays" -> [0, 1, 2, 3, 4]`, `"weekends" -> [5, 6]`, `"all" -> null`).
  - Add `customPresetSeedDaysForFilter(filter: RoutineDayFilter, currentPreset?: RoutineDaysPreset): number[]` returning `[5]` (Saturday) when `filter === "weekends"` or `currentPreset === "weekends"` (and `[0]` otherwise), so switching a row or new-stop preset to `"Custom"` while viewing **Weekends** does not immediately hide the row!
  - Add `findHiddenRoutineOverlapIndices(entries: readonly RoutineEntry[], overlappingIndices: ReadonlySet<number>, filter: RoutineDayFilter): number[]`.
  - Add `formatRoutineCompactDayBadge(days?: readonly number[] | null): string | null` returning `null` for `Every Day`, `"Wkdy"` for Weekdays, `"Wknd"` for Weekends, and concise day abbreviations (e.g., `"Mon"`, `"Mon/Wed"`) for custom subsets.
- **FR-3.2 (`RoutineStopsEditor.tsx` Filter Bar & Ergonomics):**
  - Accept optional `unitKey?: string` (falling back to `unitLabel`) and `initialDayFilter?: RoutineDayFilter` (default `"all"`, enabling deterministic SSR testing). Reset `dayFilter = "all"`, `movedOutNotice = null`, and `pendingDaysTouched = false` whenever the unit key changes so switching characters in Codex never leaks filter state across characters.
  - Render a compact segmented filter bar (`All (N)`, `Weekdays (N)`, `Weekends (N)`) inside `.routine-stops-editor` **only when** `hasDayRestrictedStops` is `true` (automatically resetting `dayFilter` to `"all"` if edits/deletions remove all day-specific stops).
  - Because `RoutineStopsEditor` powers Campaign Character Schedule (`CampaignCharacterScheduleTab` → `ScheduleEditor`), NPC Party Schedule (`PartyManagementModal` → `ScheduleEditor`), Character Inspector (`CharacterDefaultRoutineSection`), World Cast Quick Editor (`WorldCastQuickEditor` → `CharacterDefaultRoutineSection`), New Campaign Step 3, and `GmMovementProposalCard`, the filter is automatically available both inside and outside campaigns.
  - **Index integrity:** Every filtered row preserves its **original index** (`originalIdx`) in `entries` for `aria-label` numbering, overlap highlighting (`overlappingRows.has(originalIdx)`), edits, and removals.
  - **Add Stop default & `"Custom"` preset sync:** Track `pendingDaysTouched`. When switching `dayFilter` while untouched, set `pendingDays` via `defaultDaysForRoutineFilter(nextFilter)`. Reset `pendingDaysTouched = false` after `handleAdd` while keeping `pendingDays` aligned with the active filter for rapid multi-stop entry. Use `customPresetSeedDaysForFilter(dayFilter, currentPreset)` whenever switching a row or the Add-Stop row to `"custom"`.
  - **Moved-out-of-view & hidden overlap safeguards:**
    - If editing an existing row's days OR adding a stop with manually overridden days causes that stop not to match the active `"weekdays"`/`"weekends"` filter, display a subtle inline notice (e.g., `"Stop moved out of Weekends view."` / `"Added stop is outside Weekends view."`) with a 1-click **Show All** button (cleared on filter change, unit change, or dismiss).
    - If `hasOverlaps` is `true` and `findHiddenRoutineOverlapIndices(entries, overlappingRows, dayFilter).length > 0`, display an explicit `"Some overlapping stops are hidden by the current filter."` message + **Show All** button inside the overlap alert.
  - **Empty filtered state:** When a filter matches 0 rows (e.g., all stops are `Weekdays` only and `Weekends` is selected), render a compact empty-filter message with a **Show All** button.
  - **Clear Routine clarity:** Keep the filter bar visually inside `.routine-stops-editor` (below the section header) and set `title="Clear all routine stops"` + descriptive `aria-label` on **Clear Routine** in `ScheduleRoutineSection.tsx` and `CharacterDefaultRoutineSection.tsx` so full-routine clearing is unambiguous even while filtered.
- **FR-3.3 (`PartyPlanSummary.tsx` Read-Only Chip Tags):**
  - Append a compact day badge (`formatRoutineCompactDayBadge(entry.days_of_week)`) to read-only `.routine-stop-chip` items in `PartyPlanSummary` **only when `!hiddenStop`** and the stop is day-restricted (`Every Day` and redacted secret stops omit the badge).

### FR-4: Out-of-Campaign Map Picker Parity & Immediate-Container Grouped Location Selectors
- **FR-4.1 (`frontend/src/utils/locationGrouping.ts` & `<GroupedLocationOptions>`):**
  - Export `buildGroupedLocationOptions(locations: readonly LocationNode[], containers?: readonly LocationContainer[]): LocationSelectGroups` returning ordered container groups (each with `containerId`, `label`, `locations`) plus `topLevelLocations` (`container_id === null` or unknown container) and `hasContainers: boolean`.
  - Group each location by its **immediate container** (`loc.container_id`) and build concise ancestor breadcrumb labels by walking `parent_container_id` (root-to-leaf joined with `" › "`, guarded against cycles/self-links with a visited `Set<string>`), e.g., `"Lower Ward › Rusty Anchor Inn"` (L2 › L1) or `"Lower Ward"` (room directly inside L2). Only emit container groups containing at least 1 location from `locations`.
  - When `containers` is empty or no location in `locations` resolves to a valid container, `hasContainers` is `false` and callers render a flat `<option>` list with no redundant `"Top-Level"` wrapper.
  - Create `frontend/src/components/shared/GroupedLocationOptions.tsx` supporting optional `formatOptionLabel?: (loc: LocationNode) => string` (preserving `" (Start)"` suffixes) so `RoutineStopsEditor`, `CharacterBaseTab`, and `WorldCastQuickEditor` share one implementation.
- **FR-4.2 (`CharacterDefaultRoutineSection.tsx` Map Picker Parity & Modal Safety):**
  - Wire `MapLocationPickerModal` into `CharacterDefaultRoutineSection` via `RoutineStopsEditor`'s `onPickLocation` callback **only when `!readOnly`** (passing `linkedWorld.locations`, `linkedWorld.containers ?? []`, `linkedWorld.edges`, `unlockLore={true}`, `originLocationId={effectiveStartLocationId}`, `unitSpeedModifier`, `knownSecretLinks`, `bypassBlockedLinks`). When `readOnly` is `true`, omit `onPickLocation` so read-only views never mount or trigger the picker.
  - Guard portal event propagation in `MapLocationPickerModal.tsx`:
    - Call `e.stopPropagation()` on `.map-picker-backdrop` `onClick` so clicking the map-picker backdrop inside `CharacterInspectorModal` or `WorldInspectorModal` never bubbles through the React portal to close the parent modal.
    - Unconditionally call `e.preventDefault(); e.stopPropagation();` on non-IME `Enter` inside the map-picker search `<input>` (even when `searchResults.length === 0`) so pressing `Enter` while searching never submits an ancestor `<form>` such as `WorldCastQuickEditor`'s `<form onSubmit={handleFormSubmit}>`.
  - In `RoutineStopsEditor.tsx:249`, display `"Unknown / Removed Location"` (never raw `entry.location_id` UUIDs) on `.schedule-dest-btn` when `!isSecret && !locNameById[entry.location_id]`.
- **FR-4.3 (`RoutineStopsEditor.tsx` Fallback `<select>` & Caller Threading):**
  - Add optional `containers?: LocationContainer[]` to `RoutineStopsEditorProps` and render `<GroupedLocationOptions>` inside both existing-row and new-stop `<select>` elements when `onPickLocation` is omitted.
  - Thread `containers` from:
    - `NewCampaignPartiesStep.tsx` (already receives `selectedWorld`) -> its own `RoutineStopsEditor`, `NewCampaignSoloRow.tsx`, and `NewCampaignNpcPartyBuilder.tsx`.
    - `ChatTurnFeed.tsx` (`bundle.containers ?? []`) -> `GmTalkDrawer.tsx` (`visibleContainers?: LocationContainer[]`, compacting existing lines to stay `<= 797 LOC`) -> `GmMovementProposalCard.tsx` (`allowedLocations` + `visibleContainers` -> `RoutineStopsEditor`, ensuring Player Mode only emits containers holding `>= 1` reachable location).
    - `CharacterDefaultRoutineSection.tsx` (`containers={linkedWorld?.containers}` passed defensively alongside `onPickLocation`).
- **FR-4.4 (Sibling Default Starting Location Dropdowns):**
  - Reuse `<GroupedLocationOptions>` with `formatOptionLabel` in `CharacterBaseTab.tsx` (`charStartLocations` + `linkedWorld?.containers`, preserving `isWorldBundled && loc.is_starting_location ? " (Start)" : ""`) and `WorldCastQuickEditor.tsx` (`world.locations` + `world.containers`, preserving `loc.is_starting_location ? " (Start)" : ""`).

---

## 4. Acceptance Criteria
- Applying or dismissing a `WorkspaceGmProposalCard` immediately collapses it to its compact header (preserving `Applied`/`Partially Applied`/`Dismissed` + `CoW copy` pills), while failed applies keep it open with the error message.
- Resolved `GmChapterProposalCard` (`confirmed` and `cancelled`) keeps **Open Chapter** clickable in the header while collapsed, with no duplicate button when pending.
- Saving the map via either **Save Map** or outer **Save World** clears `"Applied auto-layout to current view. Save Map to persist."` (and other `"reminder"` notices); `"Map saved."` auto-dismisses after `3500ms` while `"error"` notices remain visible until dismissed.
- `RoutineStopsEditor` displays `All (N)` / `Weekdays (N)` / `Weekends (N)` whenever day-restricted stops exist, includes `Every Day` stops in both `Weekdays` and `Weekends`, preserves original indices, seeds `"Custom"` presets safely for the active filter, resets on unit changes, and never silently hides overlap errors.
- `CharacterDefaultRoutineSection` opens `MapLocationPickerModal` when editable (and never when `readOnly`), prevents backdrop/Enter-key portal leaks over `CharacterInspectorModal` / `WorldCastQuickEditor`, and all fallback routine + Default Starting Location `<select>` dropdowns group by immediate container with ancestor breadcrumbs when containers exist.
- All frontend lint, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `test`, `check_code_budgets.py --check`, and `generate_arch_docs.py --check` checks pass.
