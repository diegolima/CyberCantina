---
feature: audit-phase3b-world-sheet-dirty-registry
target_version: 0.106.0
epic: engineering-hardening-and-guardrails
github_issue: 21
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 3B: World Sheet Dirty-State & Save Registry (`F6`)

**Status:** Completed (`0.106.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#21](https://github.com/diegolima/CyberCantina/issues/21)

---

## 1. Problem Statement

`WorldInspectorModal` currently tracks embedded editor dirty state and save execution through scattered boolean state, ref objects, and multi-layer prop drilling:

1. **Fragmented Dirty & Save Plumbing:** `useWorldInspectorState.ts` separately manages `isDirty`, `campaignWorldLoreDirty`, `campaignMapDirty`, `codexScheduleDirty`, `campaignMapSaveRef`, and `codexScheduleSaveRef`, drilling `onCampaignMapDirtyChange`, `campaignMapSaveRef`, `onScheduleDirtyChange`, and `scheduleContext.scheduleSaveRef` through `WorldInspectorModal.tsx` -> `WorldCodexTab.tsx` -> `useWorldCodexData.ts` -> `CodexDetailPane.tsx` -> `CodexCharacterDetail.tsx` -> `CampaignCharacterScheduleTab.tsx` and `WorldInspectorBaseAndMapTabs.tsx`.
2. **Silent Data Loss on Codex Navigation:** While a character's Schedule has unsaved edits in `WorldCodexTab`, switching to another Codex entry, pressing `ArrowUp`/`ArrowDown` in the list, clicking `All Categories`, opening another section, opening a Mechanics topic, jumping to a Lore entry, adding a Lore entry, filtering search so the edited character disappears (`useWorldCodexState.ts:314-335`), or clearing Global Search when `activeSection === null` (`useWorldCodexData.ts:166-167`) unmounts `CampaignCharacterScheduleTab` and silently discards unsaved schedule changes.

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Preserve Context-Free Sub-Editors:** `ScheduleEditor` (reused in `PartyManagementModal`) and `SpatialTopologyView` (reused standalone and in world-inspector/wizard modes) keep their existing `saveHandleRef` / `onDirtyChange` prop contracts unchanged without importing `WorldSheetDirtyContext`.
- **Verification & Quality Gates:** Zero ESLint `react-hooks` warnings (`--max-warnings=0`), clean-room `tsc`, zero `dependency-cruiser` runtime cycles (`arch:check`), `css:audit`, `build`, `vitest`, `check_code_budgets.py --check-clean-caps`, and `generate_arch_docs.py --check`.

---

## 3. Requirements & Acceptance Criteria

### A. Pure Modal-Scoped Dirty-State & Save Registry (`frontend/src/components/world/inspector/worldSheetDirtyRegistry.ts`)
Create a pure, framework-free TypeScript store module:
- Export types:
  - `WorldSheetEditorId = "codex-schedule" | "campaign-map" | "campaign-world-lore" | (string & {})`
  - `WorldSheetSaveResult = { ok: boolean; error?: string }`
  - `WorldSheetSubEditorRegistration`: `{ tab: WorldTab; priority: number; label: string; missingHandlerError: string; saveErrorFallback: string; isDirty: boolean; getSaveHandler: (() => (() => Promise<WorldSheetSaveResult>) | null) }`
  - `WorldSheetDirtySnapshot`: `{ dirtyIds: readonly WorldSheetEditorId[]; hasAnyDirty: boolean; isDirty: (id: WorldSheetEditorId) => boolean }`
- Export `createWorldSheetDirtyRegistryStore()` supporting:
  - `register(id, entry)` returning an unsubscribe/unregister token-guarded cleanup function (`unregister()`) so rapid re-mounts or StrictMode cleanups never clear a newer registration of the same `id`.
  - `setDirty(id, dirty)` updating dirty status and notifying subscribers only when state actually changes (with pre-emptive rebuild of memoized snapshot).
  - `isDirty(id)`, `hasAnyDirty()`, `getDirtyEntries(filter?)` (sorted by ascending `priority`, tie-breaking by `id`).
  - `saveAllDirty({ onFocusTab, filter })`:
    1. Pre-flight check: resolve `const fn = entry.getSaveHandler()` for all matching dirty entries first; if any resolves to `null`, call `onFocusTab(entry.tab)` and return `{ ok: false, error: entry.missingHandlerError }` *before* running any save handler.
    2. Sequential execution: iterate sorted dirty entries, await the resolved `fn()`, and on `{ ok: false }` focus `entry.tab`, keep `entry.isDirty = true`, and return `{ ok: false, error: res.error || entry.saveErrorFallback }`.
    3. On success for an entry, clear `entry.isDirty = false` and notify subscribers.
  - `subscribe(listener)` and `getSnapshot()` returning a referentially cached `WorldSheetDirtySnapshot` (safe for `useSyncExternalStore`).

### B. React Context & Sub-Editor Registration Hook (`frontend/src/components/world/inspector/WorldSheetDirtyContext.tsx`)
Create context wrapper and hooks:
- `WorldSheetDirtyProvider`: accepts `store: WorldSheetDirtyRegistryStore` and provides it via React Context.
- `useOptionalWorldSheetDirtyRegistry(): WorldSheetDirtyRegistryStore | null`: safely returns `null` when rendered outside `WorldInspectorModal` (e.g., SSR unit tests, `PartyManagementModal`).
- `useWorldSheetDirtySnapshot(store?)`: subscribes via `useSyncExternalStore` using cached `getSnapshot()` and static clean server snapshot (`CLEAN_DIRTY_SNAPSHOT`) for SSR safety.
- `useWorldSheetSubEditor({ id, tab, priority, label, missingHandlerError, saveErrorFallback, isDirty, getSaveHandler, enabled = true, store })`:
  - Resolves `store ?? contextStore`, stores `getSaveHandler` in a latest-value `useRef` so changing closures never trigger re-registration or hook listener churn (`react-hooks/exhaustive-deps` compliant), and lets `saveAllDirty` inspect live ref state (`getSaveHandler()`) at save pre-flight time.
  - Registers `(id, ...)` in an effect when `targetStore && enabled`, updates dirty status via `setDirty(id, isDirty)`, and unregisters safely via token-guarded cleanup on disable/unmount.

### C. Replace Prop-Drilled Dirty/Save Chains in `WorldInspectorModal`
- **`WorldInspectorModal.tsx` & `useWorldInspectorState.ts`:**
  - Instantiate one modal-scoped `dirtyRegistry = useMemo(() => createWorldSheetDirtyRegistryStore(), [])` inside `useWorldInspectorState` and wrap `WorldInspectorModal` JSX in `<WorldSheetDirtyProvider store={s.dirtyRegistry}>` (note: because `useWorldInspectorState` runs above `<WorldSheetDirtyProvider>`, it passes `store: dirtyRegistry` explicitly — or calls `dirtyRegistry` methods directly — for `"campaign-world-lore"`).
  - Subscribe to `dirtySnapshot = useWorldSheetDirtySnapshot(dirtyRegistry)` inside `useWorldInspectorState`.
  - Track `"campaign-world-lore"` directly on `dirtyRegistry` when `isCampaignMode && campaignWorldLoreDirty` so `effectiveIsDirty` preserves `mode === "wizard" ? true : isCampaignMode ? isDirty || dirtySnapshot.hasAnyDirty : isDirty` and `hasSubEditorDirty` on `WorldInspectorFooter` receives `s.dirtySnapshot.hasAnyDirty`.
  - Pass `scheduleContext={s.isCampaignMode ? { ... } : undefined}` in `WorldInspectorModal.tsx` so non-campaign inspector/wizard modes never register `"codex-schedule"`.
  - Remove `campaignMapDirty`, `codexScheduleDirty`, `campaignMapSaveRef`, `codexScheduleSaveRef`, `onCampaignMapDirtyChange`, and `onScheduleDirtyChange` from `useWorldInspectorState`, `WorldInspectorModal.tsx`, `WorldInspectorBaseAndMapTabs.tsx`, `WorldCodexTab.tsx`, `useWorldCodexData.ts`, `CodexDetailPane.tsx`, `CodexCharacterDetail.tsx`, and `CodexCharacterScheduleContext`.
- **`WorldInspectorMapTab` (`WorldInspectorBaseAndMapTabs.tsx`):**
  - Own local `mapDirty` state and `mapSaveRef` passed into `SpatialTopologyView`, and register `"campaign-map"` (`tab: "map"`, `priority: 20`, `getSaveHandler: () => { const fn = mapSaveRef.current; return fn ? async () => ({ ok: await fn() }) : null; }`, `missingHandlerError: "Unable to save map changes right now. Switch to the Map tab and click Save Map."`, `saveErrorFallback: "Unable to save map changes. Review the error banner on the Map tab."`) via `useWorldSheetSubEditor({ ..., enabled: isCampaignMode })`.
- **`CampaignCharacterScheduleTab.tsx`:**
  - Own local `scheduleSaveRef` passed into `ScheduleEditor`, and register `"codex-schedule"` (`tab: "codex"`, `priority: 10`, `getSaveHandler: () => scheduleSaveRef.current`, `missingHandlerError: "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule."`, `saveErrorFallback: "Fix the highlighted character schedule issue before saving."`) via `useWorldSheetSubEditor({ ..., enabled: Boolean(scheduleContext) })`.
  - Update the unmount cleanup in `CampaignCharacterScheduleTab` so `"codex-schedule"` dirty flag resets cleanly if unmounted intentionally.
- **`saveWorldInspectorChanges` (`worldInspectorActions.ts`):**
  - Accept `dirtyRegistry: WorldSheetDirtyRegistryStore` instead of the individual dirty booleans/refs and preserve exact execution order:
    1. Validate campaign world lore draft (`campaignUnlockLore && dirtyRegistry.isDirty("campaign-world-lore") && onSaveCampaignWorldLore`).
    2. `const subRes = await dirtyRegistry.saveAllDirty({ onFocusTab: setActiveTab, filter: (entry) => entry.id !== "campaign-world-lore" });` (runs `"codex-schedule"` before `"campaign-map"`; aborts before `onSaveCampaignWorldSettings` on missing handler or error).
    3. `onSaveCampaignWorldSettings(...)` if `isDirty`.
    4. `onSaveCampaignWorldLore(...)` if validated lore draft exists (`setCampaignWorldLoreDirty(false)`).
    5. Clear `setIsDirty(false)`, `setJustSaved(true)`, `onSaved(world, closeAfter)`.

### D. Codex Item-Switch Leave Guard (`codexLeaveGuard.ts`, `useWorldCodexState.ts`, `WorldCodexTab.tsx`)
- Create pure helper `frontend/src/components/world/codex/codexLeaveGuard.ts` with:
  - `shouldGuardCodexNavigation({ hasUnsavedCodexEditor, currentEntryKey, nextEntryKey, leavingTwoPane }): boolean` — returns `true` iff `hasUnsavedCodexEditor` is `true` and (`leavingTwoPane` is `true` OR `nextEntryKey !== currentEntryKey`).
  - `CODEX_SCHEDULE_LEAVE_GUARD_PROMPT: NavigationGuardPrompt` (`title: "Discard unsaved schedule changes?"`, `message: "You have unsaved schedule edits for this character. Discard them and switch views?"`, `confirmLabel: "Discard & Switch"`, `cancelLabel: "Stay"`).
- Update `useWorldCodexState.ts` and `WorldCodexTab.tsx`:
  - Read `dirtyRegistry = useOptionalWorldSheetDirtyRegistry()` and `dirtySnapshot = useWorldSheetDirtySnapshot(dirtyRegistry)`; `hasUnsavedCodexEditor = dirtySnapshot.isDirty("codex-schedule")`.
  - Store deferred navigation in `pendingCodexNav: (() => void) | null` state (`{ prompt: CODEX_SCHEDULE_LEAVE_GUARD_PROMPT, apply: () => void } | null`) and gate all Codex item/view transitions through `guardCodexNavigation(nextTarget, apply)`:
    1. Entry click (`selectEntryForDetail`).
    2. List keyboard `ArrowUp`/`ArrowDown` (`handleListKeyDown`).
    3. Clicking `"All Categories"` (`handleBackToHub`).
    4. Opening another section (`handleOpenSection`).
    5. Opening a Mechanics topic (`handleOpenMechanicsTopic`).
    6. Clicking `"Search All"` from a category (`handleSearchAllFromCategory`).
    7. Clicking `"+ Add Entry"` (`handleAddLoreEntry`).
    8. Jumping to a lore ID (`handleJumpToLoreId`).
    9. Clearing/emptying `globalQuery` while `activeSection === null` (X button, Escape clear, or typing empty string, since `isTwoPaneMode` drops to `false`), replacing all inline `s.setGlobalQuery(...)` / `s.setActiveSection(null)` calls in `WorldCodexTab.tsx` with guarded handlers (`s.handleGlobalQueryChange`, `s.handleClearGlobalSearch`, `s.handleSearchAllFromCategory`).
    10. Incoming `externalFocusRequest` targeting a different entry/section while `hasUnsavedCodexEditor` is `true` — tracked by `lastHandledExternalFocusNonceRef` (`externalFocusRequest.nonce`) and reading `hasUnsavedCodexEditor` / `selectedEntryKey` via latest-value refs so `loreNodes` updates or dirty transitions never re-fire stale requests, and matching `nextEntryKey === currentEntryKey` passes without prompting.
  - Protect the `visibleRowKeys` fallback `useEffect` (`useWorldCodexState.ts:314-335`) so when `hasUnsavedCodexEditor` is `true`, search filtering never auto-clears or auto-switches `selectedEntryKey`.
  - Render `<NavigationGuardModal>` inside `WorldCodexTab.tsx` when `pendingCodexNav` is non-null, registered with `useOverlayBackHandler({ id: "codex-item-leave-guard", isOpen: Boolean(pendingCodexNav), priority: 25, onClose: cancelPendingCodexNav })`.
  - On confirm (`"Discard & Switch"`): clear `dirtyRegistry?.setDirty("codex-schedule", false)` and execute the deferred transition; on cancel (`"Stay"` / Escape / Back): close only the guard modal, keeping schedule edits intact.
  - Keep same-character subtab switching (`Bio`/`Current`/`Inventory`/`Memories`/`Schedule`), mobile `← Back to list` toggle, and top-level `WorldInspectorModal` tab switching (`Codex` <-> `Map` <-> `Settings`) free of false leave prompts.

### E. Regression & Unit Test Coverage
- Create `frontend/src/components/world/inspector/worldSheetDirtyRegistry.test.ts` testing `createWorldSheetDirtyRegistryStore()` (priority ordering, pre-flight missing-handler abort before calling other savers, mid-sequence error preservation, token-guarded `unregister`, memoized snapshot reference equality for `useSyncExternalStore`).
- Create `frontend/src/components/world/codex/codexLeaveGuard.test.ts` testing `shouldGuardCodexNavigation` across all item-switch, Hub-return, Global Search exit, same-entry no-op, and clean-state cases.
- Update `frontend/src/components/__tests__/worldInspectorCampaignSave.test.tsx` to verify `saveWorldInspectorChanges` with real `createWorldSheetDirtyRegistryStore()` instances and verify registry/leave-guard wiring cleanly.

---

## 4. Non-Goals

- Do not migrate `CampaignCharacterMemoriesTab`'s independent "Apply Memories Next Turn" flow into the modal save registry.
- Do not couple `ScheduleEditor` or `SpatialTopologyView` to `WorldSheetDirtyContext` or alter `PartyManagementModal`.
- Do not introduce new CSS partials or modify `styles.css`.
