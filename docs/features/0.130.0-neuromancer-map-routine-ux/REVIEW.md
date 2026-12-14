---
feature: neuromancer-map-routine-ux
target_version: 0.130.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Review — Neuromancer Proposals, Map Notices & Routine Picker UX Polish

**Status:** Completed (`0.130.0`)  
**Builds On:** [FRD.md](./FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Strict Code-Size Budgets (`scripts/check_code_budgets.py`)
- **Trap:** Multiple target files sit at or near their `800 LOC` / `900 LOC` CI ceilings:
  - `frontend/src/components/SpatialTopologyView.tsx`: **797 / 800 LOC** (3 lines of headroom).
  - `frontend/src/components/chat/GmTalkDrawer.tsx`: **797 / 800 LOC** (3 lines of headroom — adding a multi-line `visibleContainers?: LocationContainer[]` prop/destructured field/JSX attribute would breach `800 LOC`).
  - `frontend/src/components/chat/GmMovementProposalCard.tsx`: **781 / 800 LOC** (19 lines of headroom).
  - `frontend/src/components/map/view/useTopologyPreviewsAndPersistence.ts`: **772 / 800 LOC** (28 lines of headroom).
  - `frontend/src/components/map/canvas/CanvasHtmlOverlays.tsx`: **703 / 800 LOC**.
  - `frontend/src/styles/13f-clock-routines.css`: **830 / 900 LOC** (70 lines of headroom).
- **Mitigation:**
  - Isolate map status-notice tone classification, timer cleanup, and dirty-to-clean clearing in **`frontend/src/components/map/view/useTopologyStatusNotice.ts`** (`<= 120 LOC`) and re-export it via `frontend/src/components/map/view/index.ts` (already imported by `SpatialTopologyView.tsx:69-81`, keeping `SpatialTopologyView.tsx` at `<= 798 LOC`).
  - In `GmTalkDrawer.tsx`, compact existing multi-line type imports and destructured props when adding `visibleContainers?: LocationContainer[]` so net LOC stays `<= 797`.
  - Isolate container-grouping and breadcrumb resolution in **`frontend/src/utils/locationGrouping.ts`** (`<= 120 LOC`) plus **`frontend/src/components/shared/GroupedLocationOptions.tsx`** (`<= 70 LOC`), keeping `RoutineStopsEditor.tsx`, `CharacterBaseTab.tsx`, `WorldCastQuickEditor.tsx`, and `GmMovementProposalCard.tsx` well below `800 LOC`.
  - Keep new CSS in `frontend/src/styles/13f-clock-routines.css` (`<= 50 LOC`), staying safely under `900 LOC`.
  - Run `backend/.venv/bin/python scripts/check_code_budgets.py --check` at the end of **every** stage.

---

### 2. Map Dirty-to-Clean Save Race & Complete Notice Inventory
- **Trap:**
  - Inside `runMapPersist` (`useTopologyPreviewsAndPersistence.ts:477-505`), saving via the map toolbar sets `internalDirty(false)` (or calls `onSaveMap`) **and** calls `setStatusNotice("Map saved.")`. An unconditional `useEffect` clearing notices whenever `effectiveDirty` transitions `true -> false` would immediately wipe out `"Map saved."` on the same render!
  - Across the map subsystem, there are **18 `setStatusNotice(...)` call sites** spanning `7` files (`SpatialTopologyView.tsx`, `useTopologyPreviewsAndPersistence.ts`, `useTopologyMutations.ts`, `useTopologyEdgeMutations.ts`, `useTopologyConnectionMutations.ts`, `useTopologyEntityMutations.ts`, `useTopologyPointerDrag.ts`, `CanvasLocationNodes.tsx`). Relying on fragile substring checks for just the auto-layout string would leave other pre-save notices (`"Moved into ..."`, `"Linked ..."`, etc.) stranded or accidentally auto-dismiss error/blocked-action messages.
- **Mitigation:**
  - Implement a pure exported classifier `classifyMapStatusNotice(message: string): MapStatusNoticeTone` and `resolveNoticeOnDirtyTransition(currentNotice, prevDirty, nextDirty)` in `useTopologyStatusNotice.ts`:
    - `"confirm"`: `"Map saved."`, `"Reverted last map action."`, `"Selected link ..."` → auto-dismiss after `3500ms`; **never** cleared by `true -> false` dirty transition.
    - `"reminder"`: `"Applied auto-layout..."`, `"Moved into ..."`, `"Auto-synced ..."`, `"Reconciled ..."`, `"Added unlinked ..."`, `"Grouped ..."`, `"Linked ..."` → cleared automatically on `effectiveDirty` `true -> false` transition (catching both **Save Map** and outer **Save World** in `WorldInspectorModal`).
    - `"error"` (default fallback for any blocked delete/move/convert/conflict/ghost-node message) → sticky until manually dismissed or replaced.
  - Keep `setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>` compatible so existing props and `mapTopologyDecomposition.test.tsx` remain unbroken.

---

### 3. `WorkspaceGmProposalCard` Error Handling & `defaultExpanded` Interaction
- **Trap:**
  - If an `onApply` or `onDismiss` failure sets `errorMessage` while keeping `status === "pending"`, resetting transient form state (`selectedIds`, `editedMap`) or collapsing would discard user selections.
  - Resolved cards opened explicitly with `defaultExpanded={true}` (e.g., unit tests or history inspection) must respect `defaultExpanded`.
- **Mitigation:**
  - Export pure `shouldWorkspaceProposalBeExpanded(status, defaultExpanded)` (`defaultExpanded ?? status === "pending"`).
  - Key the expand-sync `useEffect` on `[proposal.proposal_id, proposal.status]`; when `status` transitions from `"pending"` to `"applied"`, `"partially_applied"`, or `"dismissed"`, `isExpanded` updates to `false` (unless `defaultExpanded` is `true`). Failed applies keep `status === "pending"`, leaving `selectedIds`, `editedMap`, and `errorMessage` untouched.

---

### 4. `GmChapterProposalCard` Collapsed Header Action Parity
- **Trap:** `GmChapterProposalCard.tsx:351-361` renders **Open Chapter** inside `{showBody && ...}`, hiding it as soon as a proposal resolves and collapses. Placing it unconditionally in both header and footer while pending would render duplicate buttons.
- **Mitigation:** Render **Open Chapter** in `.gm-chapter-proposal-header-right` whenever `!isPending && onOpenChapter` (covering both `"confirmed"` and `"cancelled"` states), and keep the footer **Open Chapter** button only when `isPending`. Verify `gmChaptersUi.test.tsx` expectations stay green.

---

### 5. `RoutineStopsEditor` Filtered Indices, `"Custom"` Preset Banishment, Unit Switching & Hidden Overlaps
- **Trap:**
  1. Filtering `entries` before `.map((_, idx) => ...)` breaks `entries.map((item, i) => i === idx ? ...)` and `overlappingRows.has(idx)`, mutating or deleting the wrong row!
  2. `daysForRoutinePreset("custom")` (`scheduleHelpers.ts:74`) defaults to `[0]` (Monday). Switching a row or new-stop preset to `"Custom"` while on the **Weekends** filter immediately removes the row before the user can toggle Saturday/Sunday chips!
  3. Switching characters in `CampaignCharacterScheduleTab` (`ScheduleEditor` -> `ScheduleRoutineSection` -> `RoutineStopsEditor`) keeps `RoutineStopsEditor` mounted; stale `dayFilter`, `movedOutNotice`, or `pendingDaysTouched` would leak onto the next character.
  4. Manually adding a weekday stop while viewing **Weekends** (or editing a stop's days so it leaves the active filter) makes the stop vanish without explanation; colliding with a hidden stop leaves the overlap alert pointing at invisible rows.
- **Mitigation:**
  - Always index rows by `originalIdx` from `entries.map((entry, originalIdx) => ({ entry, originalIdx })).filter(...)`.
  - Add pure `customPresetSeedDaysForFilter(filter, currentPreset)` returning `[5]` when `filter === "weekends"` or `currentPreset === "weekends"` (and `[0]` otherwise).
  - Add optional `unitKey?: string` (defaulting to `unitLabel`, with `ScheduleRoutineSection` passing `unitKey` or `ScheduleEditor` passing `unitId`) to reset `dayFilter`, `movedOutNotice`, and `pendingDaysTouched` on unit switch.
  - Show inline `movedOutNotice` + **Show All** CTA when an edited or newly added stop falls outside `"weekdays"`/`"weekends"`, surface `findHiddenRoutineOverlapIndices(...)` inside the overlap alert with **Show All**, and auto-reset `dayFilter` to `"all"` when `!hasDayRestrictedStops`.

---

### 6. Portal Event Bubbling & Form Submission (`MapLocationPickerModal` Inside `CharacterInspectorModal` / `WorldCastQuickEditor`)
- **Trap:**
  - `WorldCastQuickEditor.tsx:218` wraps `CharacterDefaultRoutineSection` inside `<form onSubmit={handleFormSubmit}>`. Because React portals bubble synthetic events along the **React component tree** rather than the DOM tree:
    1. Clicking `.map-picker-backdrop` (`MapLocationPickerModal.tsx:379`, which currently omits `e.stopPropagation()`) inside `CharacterInspectorModal` or `WorldInspectorModal` can bubble `onClick` to the parent modal's `.modal-backdrop` (`requestClose`)!
    2. Pressing `Enter` inside `MapLocationPickerModal`'s search `<input type="search">` (`lines 406-421`) currently only calls `e.preventDefault()` when `searchResults.length > 0`—a zero-result `Enter` can submit `WorldCastQuickEditor`'s `<form>`!
- **Mitigation:**
  - Add `e.stopPropagation()` to `.map-picker-backdrop`'s `onClick` (`e.stopPropagation(); requestClose();`).
  - Unconditionally call `e.preventDefault(); e.stopPropagation();` on non-IME `Enter` inside `MapLocationPickerModal`'s search `<input>`, regardless of `searchResults.length`.
  - Pass `onPickLocation={readOnly ? undefined : ...}` in `CharacterDefaultRoutineSection` so read-only character inspection never mounts or opens `MapLocationPickerModal`.
  - Keep `MapLocationPickerModal`'s existing `useOverlayBackHandler({ priority: 20 })` + `useModalDialog` stack (`openDialogStack` handles Escape cleanly) and `.map-picker-backdrop` `z-index: calc(var(--z-modal) + 200)`.
  - In `RoutineStopsEditor.tsx:249`, replace raw `entry.location_id` fallback on `.schedule-dest-btn` with `"Unknown / Removed Location"`.

---

### 7. Immediate-Container Grouping & Player-Mode Spoiler Safety (`locationGrouping.ts`)
- **Trap:**
  - Locations can reside directly in L2–L4 containers (with no L1 parent), in nested L2 › L1 chains, or in cycles/orphaned container IDs on malformed drafts.
  - In Player Mode (`GmMovementProposalCard` with `unlockLore = false`), `visibleContainers` could include containers whose only rooms are unrevealed secret rooms; rendering empty `<optgroup>` labels would leak secret building/zone names!
  - `CharacterBaseTab` and `WorldCastQuickEditor` append `" (Start)"` to starting locations inside `<select>`.
- **Mitigation:**
  - Group strictly by immediate `loc.container_id`, walking `parent_container_id` with a `visited` `Set<string>` cycle guard for breadcrumb labels (`"Lower Ward › Rusty Anchor Inn"`), and **only emit container groups holding `>= 1` location from the provided `locations` slice** (`allowedLocations` in Player Mode).
  - When `hasContainers === false`, render flat `<option>` elements without redundant headers.
  - Support `formatOptionLabel?: (loc: LocationNode) => string` on `<GroupedLocationOptions>` and preserve disabled stale/unknown/secret selected options at the top of `<select>` controls.

---

### 8. Node-Only Vitest Testability & Clean-Room TypeScript Compliance
- **Trap:** CyberCantina's Vitest suite runs in pure Node **without `jsdom` or `@testing-library/react`**; `useEffect` transitions and click handlers cannot be mounted interactively via `renderToStaticMarkup` alone.
- **Mitigation:**
  - Export pure deterministic state/classifier/filter/grouping functions and test every branch directly in Vitest alongside `renderToStaticMarkup` SSR checks:
    - Stage 1: `shouldWorkspaceProposalBeExpanded` + SSR for `WorkspaceGmProposalCard` and `GmChapterProposalCard` (collapsed resolved **Open Chapter** vs pending footer **Open Chapter**).
    - Stage 2: `MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS`, `classifyMapStatusNotice`, and `resolveNoticeOnDirtyTransition` across all 18 real map notice patterns + dirty transition matrix.
    - Stage 3: `matchesRoutineDayFilter`, `countRoutineDayFilterMatches`, `defaultDaysForRoutineFilter`, `customPresetSeedDaysForFilter`, `findHiddenRoutineOverlapIndices`, and `formatRoutineCompactDayBadge` + `initialDayFilter` prop on `RoutineStopsEditor` for SSR verification of filtered rows, empty-filter state, hidden-overlap warning, and `PartyPlanSummary` day badges (including secret redaction).
    - Stage 4: `buildGroupedLocationOptions` (all container depths, L2-direct rooms, top-level, cycles, flat fallback, filtered Player-Mode omission) + SSR checks for `CharacterDefaultRoutineSection`, `CharacterBaseTab`, `WorldCastQuickEditor`, and `GmMovementProposalCard`.
  - Enforce clean-room TypeScript (`npx tsc --typeRoots ./node_modules/@types --noEmit`), `arch:check` (`locationGrouping.ts` imports strictly from `../types`), `css:audit`, `mechanics:check`, `check_code_budgets.py --check`, and `generate_arch_docs.py --check`.
