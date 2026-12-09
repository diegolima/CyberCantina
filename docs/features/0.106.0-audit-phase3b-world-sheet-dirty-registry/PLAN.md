---
feature: audit-phase3b-world-sheet-dirty-registry
target_version: 0.106.0
epic: engineering-hardening-and-guardrails
github_issue: 21
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 3B: World Sheet Dirty-State & Save Registry (`F6`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#21](https://github.com/diegolima/CyberCantina/issues/21)

---

## Stage 0: Worktree & Feature Package Gate
- [x] Create isolated worktree `.worktrees/audit-phase3b-world-sheet-dirty-registry` (`feat/audit-phase3b-world-sheet-dirty-registry`).
- [x] Author `FRD.md`, `REVIEW.md`, `PLAN.md`, and `ARCHITECTURE.md`.
- [x] **STOP:** Obtain explicit user approval before modifying production code.

---

## Stage 1: Pure Registry Store, React Context & Codex Leave-Guard Helpers
Create standalone additive modules with zero behavioral changes to mounted components yet:
- [x] Create `frontend/src/components/world/inspector/worldSheetDirtyRegistry.ts`:
  - Export `WorldSheetEditorId`, `WorldSheetSaveResult`, `WorldSheetSubEditorRegistration` (using lazy `getSaveHandler: () => (() => Promise<WorldSheetSaveResult>) | null`), `WorldSheetDirtySnapshot` (`{ dirtyIds, hasAnyDirty, isDirty }`), `CLEAN_DIRTY_SNAPSHOT`, and `createWorldSheetDirtyRegistryStore()`.
  - Memoize `getSnapshot()` reference across clean/unchanged dirty sets for React 18 `useSyncExternalStore` safety (Trap 2).
  - Token-guard `register(id, entry)` / `unregister()` so stale unmounts cannot remove newer registrations (Trap 3).
  - Implement two-pass `saveAllDirty({ onFocusTab, filter })` resolving `entry.getSaveHandler()` pre-flight (focusing `entry.tab` and returning `entry.missingHandlerError` on `null` before calling any saver), then sequential priority-ordered saves stopping on first failure (Trap 4).
- [x] Create `frontend/src/components/world/inspector/WorldSheetDirtyContext.tsx`:
  - `WorldSheetDirtyProvider`, `useOptionalWorldSheetDirtyRegistry()`, `useWorldSheetDirtySnapshot(store?)` (passing `() => CLEAN_DIRTY_SNAPSHOT` as SSR `getServerSnapshot` per Trap 2), and `useWorldSheetSubEditor(...)` accepting optional `store` override and holding `getSaveHandler` in a latest-value `useRef` (Trap 3).
- [x] Create `frontend/src/components/world/codex/codexLeaveGuard.ts`:
  - Pure `shouldGuardCodexNavigation({ hasUnsavedCodexEditor, currentEntryKey, nextEntryKey, leavingTwoPane })` and `CODEX_SCHEDULE_LEAVE_GUARD_PROMPT` (`NavigationGuardPrompt`) preserving same-entry subtabs and top-level modal tabs (Trap 7).

---

## Stage 2: Wire Registry Into `WorldInspectorModal`, Sub-Editors & `saveWorldInspectorChanges`
- [x] Update `frontend/src/components/world/inspector/worldInspectorActions.ts`:
  - Replace `campaignMapDirty`, `codexScheduleDirty`, `campaignMapSaveRef`, `codexScheduleSaveRef`, `setCampaignMapDirty`, `setCodexScheduleDirty` on `saveWorldInspectorChanges` with `dirtyRegistry: WorldSheetDirtyRegistryStore` + `"campaign-world-lore"` pre-validation + `dirtyRegistry.saveAllDirty(...)` before `onSaveCampaignWorldSettings` and `onSaveCampaignWorldLore` (Trap 4).
- [x] Update `frontend/src/components/world/inspector/useWorldInspectorState.ts` & `frontend/src/components/world/WorldInspectorModal.tsx`:
  - Create modal-scoped `dirtyRegistry` (`useMemo`), subscribe via `useWorldSheetDirtySnapshot(dirtyRegistry)`, sync `"campaign-world-lore"` directly via explicit `store: dirtyRegistry` (`useWorldSheetSubEditor({ ..., store: dirtyRegistry, enabled: isCampaignMode })` so provider hook ordering is safe — Trap 3), preserve `effectiveIsDirty = mode === "wizard" ? true : isCampaignMode ? isDirty || dirtySnapshot.hasAnyDirty : isDirty`, pass `hasSubEditorDirty={s.dirtySnapshot.hasAnyDirty}` to `WorldInspectorFooter`, wrap modal JSX in `<WorldSheetDirtyProvider store={s.dirtyRegistry}>`, gate `scheduleContext={s.isCampaignMode ? { ... } : undefined}` (Trap 4), and remove scattered `campaignMapDirty`, `codexScheduleDirty`, `campaignMapSaveRef`, `codexScheduleSaveRef`, `onCampaignMapDirtyChange`, and `onScheduleDirtyChange` props.
- [x] Update `frontend/src/components/world/inspector/WorldInspectorBaseAndMapTabs.tsx` (`WorldInspectorMapTab`):
  - Own local `mapDirty` + `mapSaveRef` passed to context-free `SpatialTopologyView` (Trap 1) and register `"campaign-map"` (`tab: "map"`, `priority: 20`, `getSaveHandler: () => { const fn = mapSaveRef.current; return fn ? async () => ({ ok: await fn() }) : null; }`) via `useWorldSheetSubEditor({ ..., enabled: isCampaignMode })`.
- [x] Update `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx`:
  - Own local `scheduleSaveRef` passed to context-free `ScheduleEditor` (Trap 1) and register `"codex-schedule"` (`tab: "codex"`, `priority: 10`, `getSaveHandler: () => scheduleSaveRef.current`) via `useWorldSheetSubEditor({ ..., enabled: Boolean(scheduleContext) })`.
- [x] Clean up obsolete `scheduleSaveRef` / `onScheduleDirtyChange` props across `WorldCodexTab.tsx`, `useWorldCodexData.ts`, `CodexDetailPane.tsx`, and `CodexCharacterDetail.tsx`.
- [x] Confirm file LOC budgets on all modified `.ts`/`.tsx` files (`WorldInspectorBaseAndMapTabs.tsx`, `useWorldInspectorState.ts`, `worldInspectorActions.ts`, `CodexCharacterDetail.tsx` which is baseline `1,075` LOC — ensure zero net LOC growth on grandfathered files).

---

## Stage 3: Wire Codex Item-Switch Leave Guard (`useWorldCodexState.ts` & `WorldCodexTab.tsx`)
- [x] Update `frontend/src/components/world/codex/useWorldCodexState.ts`:
  - Subscribe to `dirtyRegistry` / `dirtySnapshot` (`hasUnsavedCodexEditor = dirtySnapshot.isDirty("codex-schedule")`).
  - Manage `pendingCodexNav: (() => void) | null` state plus `confirmPendingCodexNav` (calls `dirtyRegistry?.setDirty("codex-schedule", false)` before running deferred action) and `cancelPendingCodexNav`.
  - Expose guarded `handleGlobalQueryChange`, `handleClearGlobalSearch`, and `handleSearchAllFromCategory` so zero unguarded inline setters remain.
  - Gate all 10 item/view-leaving vectors through `guardCodexNavigation(...)`: row click, `ArrowUp`/`ArrowDown`, `"All Categories"`, section open, Mechanics topic open, `"Search All"` from category, `"+ Add Entry"`, lore jump, clearing/emptying `globalQuery` when `activeSection === null` (Trap 5), and differing `externalFocusRequest` guarded via `lastHandledExternalFocusNonceRef` + latest-value refs for `hasUnsavedCodexEditor` / `selectedEntryKey` (Trap 6).
  - Protect `visibleRowKeys` auto-select `useEffect` (`useWorldCodexState.ts:314-335`) so search filtering never auto-switches/deselects `selectedEntryKey` while `hasUnsavedCodexEditor` is `true` (Trap 5).
- [x] Update `frontend/src/components/world/WorldCodexTab.tsx`:
  - Replace all `5` direct inline `s.setGlobalQuery(...)` / `s.setActiveSection(null)` calls (`WorldCodexTab.tsx:117,120,130,210,211-220`) with `s.handleGlobalQueryChange`, `s.handleClearGlobalSearch`, and `s.handleSearchAllFromCategory` (Trap 5).
  - Register `useOverlayBackHandler({ id: "codex-item-leave-guard", isOpen: Boolean(s.pendingCodexNav), priority: 25, onClose: s.cancelPendingCodexNav })` (Trap 8).
  - Render `<NavigationGuardModal prompt={s.pendingCodexNav ? CODEX_SCHEDULE_LEAVE_GUARD_PROMPT : null} onConfirm={s.confirmPendingCodexNav} onCancel={s.cancelPendingCodexNav} />` (automatically topmost on `useModalDialog`'s `openDialogStack` for `Escape`, Trap 8).

---

## Stage 4: Unit & Regression Tests
- [x] Create `frontend/src/components/world/inspector/worldSheetDirtyRegistry.test.ts` testing `createWorldSheetDirtyRegistryStore` (`register`/token-guarded `unregister`, `setDirty`, priority-sorted `saveAllDirty`, pre-flight missing-handler abort before saving earlier entries, error preservation, memoized `getSnapshot`).
- [x] Create `frontend/src/components/world/codex/codexLeaveGuard.test.ts` testing `shouldGuardCodexNavigation` across positive and negative cases (item switch, Hub return, Global Search clearing, same-entry no-op, clean editor).
- [x] Update `frontend/src/components/__tests__/worldInspectorCampaignSave.test.tsx` to verify `saveWorldInspectorChanges` with real `createWorldSheetDirtyRegistryStore()` instances, `WorldSheetDirtyProvider` / `useWorldSheetSubEditor` / `NavigationGuardModal` wiring, and SSR safety (`renderToStaticMarkup` for `WorldCodexTab` + `WorldInspectorFooter`).

---

## Stage 5: Architecture Docs & Full Verification
Run inside `.worktrees/audit-phase3b-world-sheet-dirty-registry`:
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] `npm --prefix frontend run lint`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`

---

## Planned Merge-Time Wiki & Epic Updates
*(Defer until merge per CyberCantina worktree hygiene.)*
- `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` (line `51`): update the unsaved-changes bullet to note that while **Codex → Schedule** has unsaved edits, switching characters, categories, returning to the Hub, or clearing Global Search also surfaces a confirmation guard instead of silently discarding edits.
- `docs/epics/engineering-hardening-and-guardrails.md`: mark `#7` (`Phase 3B`) `completed` and link the assigned `<semver>-audit-phase3b-world-sheet-dirty-registry` directory.
- No `mechanicsCatalog.ts` updates required.
