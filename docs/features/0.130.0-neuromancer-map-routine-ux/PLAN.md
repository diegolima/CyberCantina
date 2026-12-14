---
feature: neuromancer-map-routine-ux
target_version: 0.130.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Neuromancer Proposals, Map Notices & Routine Picker UX Polish

**Status:** Completed (`0.130.0`)  
**Worktree:** `.worktrees/neuromancer-map-routine-ux` (`feat/neuromancer-map-routine-ux`)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/neuromancer-map-routine-ux` (`feat/neuromancer-map-routine-ux`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Address pre-implementation adversarial audit findings across `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Neuromancer Proposal Auto-Collapse & Chapter Header Parity
- [x] Update `frontend/src/components/workspaceGm/WorkspaceGmProposalCard.tsx`:
  - Export `shouldWorkspaceProposalBeExpanded(status: WorkspaceGmProposal["status"], defaultExpanded?: boolean): boolean`.
  - Include `proposal.status` in the `isExpanded` sync `useEffect` (`[proposal.proposal_id, proposal.status]`) using `shouldWorkspaceProposalBeExpanded` so `"applied"`, `"partially_applied"`, and `"dismissed"` automatically collapse the card to its compact header while keeping `"pending"` (and apply error states) expanded and respecting explicit `defaultExpanded`.
- [x] Update `frontend/src/components/chat/GmChapterProposalCard.tsx` (and `frontend/src/styles/05c-gm-proposals-and-routing.css` if alignment/spacing is needed):
  - Render **Open Chapter** inside `.gm-chapter-proposal-header-right` whenever `!isPending && onOpenChapter` (covering both `"confirmed"` and `"cancelled"` states) and render **Open Chapter** in `.gm-chapter-proposal-footer` only when `isPending` so resolved/expanded cards never duplicate the button.
- [x] Add/update unit & SSR tests in `frontend/src/components/__tests__/workspaceGmProposalsUi.test.tsx` and `frontend/src/components/__tests__/gmChaptersUi.test.tsx` (testing `shouldWorkspaceProposalBeExpanded`, collapsed `WorkspaceGmProposalCard` header pills, and `GmChapterProposalCard` resolved header **Open Chapter** across `confirmed` / `cancelled` / `pending`).
- [x] Verify Stage 1:
  - `npx --prefix frontend vitest run src/components/__tests__/workspaceGmProposalsUi.test.tsx src/components/__tests__/gmChaptersUi.test.tsx`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 2: Map Status Notice Lifecycle & Dirty-to-Clean Clearing
*(Keep `SpatialTopologyView.tsx <= 800 LOC` and `useTopologyPreviewsAndPersistence.ts <= 800 LOC`.)*
- [x] Create `frontend/src/components/map/view/useTopologyStatusNotice.ts` (`<= 120 LOC`) and re-export it from `frontend/src/components/map/view/index.ts`:
  - Export `MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS = 3500`, `MapStatusNoticeTone = "reminder" | "confirm" | "error"`, pure `classifyMapStatusNotice(message: string): MapStatusNoticeTone`, and pure `resolveNoticeOnDirtyTransition(currentNotice: string | null, prevDirty: boolean, nextDirty: boolean): string | null` covering all 18 real map notices (`"confirm"` = `"Map saved."`, `"Reverted last map action."`, `"Selected link ..."`; `"reminder"` = `"Applied auto-layout..."`, `"Moved into ..."`, `"Auto-synced ..."`, `"Reconciled ..."`, `"Added unlinked ..."`, `"Grouped ..."`, `"Linked ..."`; `"error"` = sticky default for blocked/conflict/ghost explanations).
  - Expose `statusNotice` and a `React.Dispatch<React.SetStateAction<string | null>>`-compatible `setStatusNotice`.
  - Clear active `"reminder"` notices on `effectiveDirty` transitioning `true -> false` (tracked via `prevDirtyRef`, preserving `"Map saved."` `"confirm"` notices set during `runMapPersist` while clearing reminders on both **Save Map** and outer **Save World** in `WorldInspectorModal`).
  - Auto-dismiss `"confirm"` notices after `3500ms` (resetting timer on new notice and cleaning up on unmount); keep `"error"` notices sticky until dismissed or replaced.
- [x] Wire `useTopologyStatusNotice(effectiveDirty)` in `frontend/src/components/SpatialTopologyView.tsx` (replacing raw `useState<string | null>(null)` via the existing `./map/view` barrel import, keeping `SpatialTopologyView.tsx <= 800 LOC`).
- [x] Add unit tests in `frontend/src/components/map/__tests__/mapTopologyDecomposition.test.tsx` covering `classifyMapStatusNotice` across all notice families, `resolveNoticeOnDirtyTransition` (`reminder` cleared vs `confirm`/`error` preserved, `false -> false` and `true -> true` no-ops), and `MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS`.
- [x] Verify Stage 2:
  - `npx --prefix frontend vitest run src/components/map/__tests__/mapTopologyDecomposition.test.tsx src/components/__tests__/mapAutoLayout.test.tsx`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 3: Character Routine Quick Weekdays / Weekends Filter & Party Chip Day Tags
*(Keep `13f-clock-routines.css <= 900 LOC` and `RoutineStopsEditor.tsx <= 800 LOC`.)*
- [x] Update `frontend/src/utils/scheduleHelpers.ts`:
  - Add `RoutineDayFilter = "all" | "weekdays" | "weekends"`, `matchesRoutineDayFilter`, `countRoutineDayFilterMatches`, `defaultDaysForRoutineFilter`, `customPresetSeedDaysForFilter`, `findHiddenRoutineOverlapIndices`, and `formatRoutineCompactDayBadge`.
- [x] Update `frontend/src/components/party/RoutineStopsEditor.tsx`:
  - Add optional `unitKey?: string` (defaulting to `unitLabel`) and `initialDayFilter?: RoutineDayFilter` (default `"all"`) props; reset `dayFilter`, `movedOutNotice`, and `pendingDaysTouched` when `unitKey ?? unitLabel` changes.
  - Render compact `All (N)` / `Weekdays (N)` / `Weekends (N)` segmented filter bar inside `.routine-stops-editor` only when `hasDayRestrictedStops` is `true` (auto-resetting `dayFilter` to `"all"` when `!hasDayRestrictedStops`).
  - Include `Every Day` stops in both `Weekdays` and `Weekends`; map all row edits, removals, `aria-label` numbering, and `overlappingRows` checks via `originalIdx` from `entries`.
  - Track `pendingDaysTouched` so switching filter sets `pendingDays` via `defaultDaysForRoutineFilter` when untouched, and resets `pendingDaysTouched = false` after `handleAdd` while preserving the active filter default.
  - Use `customPresetSeedDaysForFilter(dayFilter, currentPreset)` when switching any existing row or the Add-Stop row to `"custom"` so switching to `"Custom"` while on **Weekends** seeds Saturday (`[5]`) instead of Monday (`[0]`).
  - Surface inline `movedOutNotice` + **Show All** CTA when an edited or newly added stop falls outside `"weekdays"`/`"weekends"`, render an empty-filter state with **Show All**, and show `"Some overlapping stops are hidden by the current filter."` + **Show All** inside the overlap alert whenever `findHiddenRoutineOverlapIndices` is non-empty.
- [x] Update `frontend/src/components/party/ScheduleRoutineSection.tsx` & `frontend/src/components/party/ScheduleEditor.tsx` & `frontend/src/components/character/CharacterDefaultRoutineSection.tsx`:
  - Pass `unitKey={unitId}` from `ScheduleEditor` -> `ScheduleRoutineSection` -> `RoutineStopsEditor` (and `unitKey={characterId ?? characterName}` in `CharacterDefaultRoutineSection`).
  - Set `title="Clear all routine stops"` and descriptive `aria-label` on **Clear Routine** buttons so full-routine scope stays clear when filtered.
- [x] Update `frontend/src/components/party/PartyPlanSummary.tsx`:
  - Render compact day badges (`formatRoutineCompactDayBadge(entry.days_of_week)`) on `.routine-stop-chip` items **only when `!hiddenStop`** and day-restricted (`Every Day` and secret stops omit the badge).
- [x] Add concise styles (`<= 50 LOC`) in `frontend/src/styles/13f-clock-routines.css` (and mobile wrap adjustment in `15b-responsive-phone-and-a11y.css` if needed, keeping `13f <= 900 LOC`).
- [x] Add/update unit & SSR tests in `frontend/src/components/__tests__/clockRoutinesUi.test.tsx`, `scheduleRefinementUi.test.tsx`, and `characterAppointmentsUi.test.tsx` (covering filter helpers, `customPresetSeedDaysForFilter`, `initialDayFilter` SSR rows, empty-filter state, hidden-overlap warning, and `PartyPlanSummary` day tags + secret redaction).
- [x] Verify Stage 3:
  - `npx --prefix frontend vitest run src/components/__tests__/clockRoutinesUi.test.tsx src/components/__tests__/scheduleRefinementUi.test.tsx src/components/__tests__/characterAppointmentsUi.test.tsx`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 4: Container-Grouped Location Pickers & Out-of-Campaign Map Picker Parity
*(Keep `GmTalkDrawer.tsx <= 797 LOC` and `GmMovementProposalCard.tsx <= 800 LOC`.)*
- [x] Create `frontend/src/utils/locationGrouping.ts` (`<= 120 LOC`, importing strictly from `../types`):
  - Implement `buildGroupedLocationOptions(locations, containers)` grouping by immediate `container_id` with cycle-guarded ancestor breadcrumb labels (`"Lower Ward › Rusty Anchor Inn"` for L2›L1, `"Lower Ward"` for rooms directly inside L2–L4, `"Top-Level / Standalone"` for `container_id === null`), emitting only non-empty container groups and returning `hasContainers: false` when no locations belong to a container.
- [x] Create `frontend/src/components/shared/GroupedLocationOptions.tsx` (`<= 70 LOC`):
  - Render `<optgroup>` / `<option>` lists from `buildGroupedLocationOptions`, supporting optional `formatOptionLabel?: (loc: LocationNode) => string` for `" (Start)"` suffixes.
- [x] Update `frontend/src/components/map/MapLocationPickerModal.tsx` & `frontend/src/components/party/RoutineStopsEditor.tsx`:
  - In `MapLocationPickerModal.tsx`: call `e.stopPropagation()` on `.map-picker-backdrop` `onClick`, and always call `e.preventDefault(); e.stopPropagation();` on non-IME `Enter` inside the search `<input>` (even when `searchResults.length === 0`) so portal events never close parent modals or submit `WorldCastQuickEditor`'s `<form>`.
  - In `RoutineStopsEditor.tsx`: add optional `containers?: LocationContainer[]` prop, render `<GroupedLocationOptions>` in both fallback `<select>` controls when `onPickLocation` is omitted, and change `.schedule-dest-btn` missing-location fallback from raw `entry.location_id` to `"Unknown / Removed Location"`.
- [x] Update `frontend/src/components/character/CharacterDefaultRoutineSection.tsx`:
  - Wire `MapLocationPickerModal` via `onPickLocation={readOnly ? undefined : ...}` into `RoutineStopsEditor` (using `linkedWorld.locations`, `linkedWorld.containers ?? []`, `linkedWorld.edges`, `unlockLore={true}`, `originLocationId={effectiveStartLocationId}`, `unitSpeedModifier`, `knownSecretLinks`, `bypassBlockedLinks`) and pass `containers={linkedWorld?.containers}` defensively.
- [x] Thread `containers` to remaining `RoutineStopsEditor` callers:
  - `NewCampaignPartiesStep.tsx` (already has `selectedWorld`) -> its own `RoutineStopsEditor`, `NewCampaignSoloRow.tsx`, and `NewCampaignNpcPartyBuilder.tsx`.
  - `ChatTurnFeed.tsx` (`bundle.containers ?? []`) -> `GmTalkDrawer.tsx` (`visibleContainers?: LocationContainer[]`, compacting multi-line prop/import formatting so `GmTalkDrawer.tsx <= 797 LOC`) -> `GmMovementProposalCard.tsx` (`allowedLocations` + `visibleContainers` -> `RoutineStopsEditor`, guaranteeing Player Mode never exposes secret-only container names).
- [x] Update Default Starting Location `<select>` controls in `frontend/src/components/character/CharacterBaseTab.tsx` and `frontend/src/components/world/WorldCastQuickEditor.tsx` to use `<GroupedLocationOptions>` with `formatOptionLabel` preserving `" (Start)"`.
- [x] Add/update Vitest tests for `locationGrouping.ts`, `CharacterDefaultRoutineSection` (map picker `.schedule-dest-btn`, `"Unknown / Removed Location"` fallback, `readOnly` guard), `CharacterBaseTab`, `WorldCastQuickEditor` (`<optgroup>` + `" (Start)"`), `NewCampaignSoloRow`, and `GmMovementProposalCard` (Player-Mode secret container omission).
- [x] Verify Stage 4:
  - `npx --prefix frontend vitest run src/components/__tests__/characterDefaultRoutinesUi.test.tsx src/components/__tests__/worldBundledCharactersUi.test.tsx src/components/__tests__/narrativeRoutinesUi.test.tsx src/components/__tests__/mapScheduleCodexUxPolish.test.tsx`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 5: In-App Codex & Planned Wiki Updates
- [x] Review `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`schedule`, `gm-neuromancer`, `map` topics) and update concisely if routine filtering or out-of-campaign map picker parity warrants a brief bullet.
- [x] Record exact planned `../cybercantina-wiki` edits here (to be applied only at merge time per `AGENTS.md`):
  - `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md`: document the map location picker inside Character Default Daily Routine and immediate-container grouping in Starting Location / Step 3 dropdowns.
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document the `All` / `Weekdays` / `Weekends` filter bar in Routine editors, `Every Day` inclusion semantics, and compact day badges on party schedule summaries (plus `Open Chapter` quick jump on collapsed GM chapter cards).
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document auto-clearing of pre-save map notices on save and auto-dismissal of saved confirmation pills.

---

## Stage 6: Verification & Merge Readiness
- [x] Run full frontend verification inside `.worktrees/neuromancer-map-routine-ux/`:
  - `npm --prefix frontend run lint`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
- [x] Regenerate & verify architecture docs and code budgets:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] Present review summary and wait for user go-ahead before committing/merging/updating wiki.
- [x] Pre-merge adversarial audit fixes applied (`RoutineStopsEditor` Add-Stop day reset, stable draft `unitKey`, sequenced `useTopologyStatusNotice` confirmation timer reset, `CharacterDefaultRoutineSection` stale `pickerState` clearing, and strengthened Vitest negative/edge coverage) with full backend + frontend suites green.
