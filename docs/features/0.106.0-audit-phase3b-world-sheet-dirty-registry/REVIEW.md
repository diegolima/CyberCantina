---
feature: audit-phase3b-world-sheet-dirty-registry
target_version: 0.106.0
epic: engineering-hardening-and-guardrails
github_issue: 21
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Adversarial Review
## Phase 3B: World Sheet Dirty-State & Save Registry (`F6`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#21](https://github.com/diegolima/CyberCantina/issues/21)

---

## 1. Traps, Edge Cases & Planned Mitigations

### Trap 1: Coupling Context-Free Editors (`ScheduleEditor`, `SpatialTopologyView`) to Modal Context
- **Problem:** `ScheduleEditor` (`frontend/src/components/party/ScheduleEditor.tsx`) is reused in `PartyManagementModal` and `SpatialTopologyView` (`frontend/src/components/SpatialTopologyView.tsx`) is reused standalone and inside `MapExpandModal`. Importing `WorldSheetDirtyContext` inside either shared component would couple reusable canvas/schedule editors to World Sheet state and risk `useOptionalWorldSheetDirtyRegistry()` drift or `arch:check` tangles.
- **Mitigation:** Keep `ScheduleEditor` and `SpatialTopologyView` 100% unchanged, retaining their existing `saveHandleRef` and `onDirtyChange` props. Adapter wrappers inside the World Sheet (`CampaignCharacterScheduleTab.tsx` and `WorldInspectorMapTab` in `WorldInspectorBaseAndMapTabs.tsx`) own local refs/booleans and register into `WorldSheetDirtyContext` via `useWorldSheetSubEditor` (wired into Stage 2).

### Trap 2: `useSyncExternalStore` Snapshot Referential Instability & SSR Missing Server Snapshot
- **Problem:** Returning a fresh object literal `{ dirtyIds: [...], hasAnyDirty, ... }` inside `store.getSnapshot()` triggers an infinite React 18 re-render loop ("The result of getSnapshot should be cached to avoid an infinite loop"). Additionally, `frontend` tests execute `ReactDOMServer.renderToStaticMarkup` in Node (`vitest` environment: `node`), which throws if `useSyncExternalStore` omits the 3rd `getServerSnapshot` argument or returns a non-cached object.
- **Mitigation:** Pre-compute and cache `currentSnapshot: WorldSheetDirtySnapshot` inside `createWorldSheetDirtyRegistryStore()`, rebuild it *only* inside `_recomputeSnapshot()` when the sorted dirty ID list or membership changes, expose `getSnapshot` returning that cached reference, and pass a module-constant `CLEAN_DIRTY_SNAPSHOT` as the 3rd `getServerSnapshot` argument to `useSyncExternalStore` (wired into Stages 1 and 4).

### Trap 3: Stale Unmount Cleanup, Provider Hook Ordering & Latest Handler Refs
- **Problem:**
  1. When switching or remounting sub-editors with the same `id` (or under React 18 StrictMode double-effect invocation), an unguarded `unregister(id)` cleanup from the outgoing mount can delete the incoming mount's registration.
  2. Listing an inline `getSaveHandler` callback directly in `useEffect` dependencies re-registers on every render.
  3. Calling `useWorldSheetSubEditor` inside `useWorldInspectorState` via `useContext` alone returns `null`, because `useWorldInspectorState` executes *above* `<WorldSheetDirtyProvider>` in `WorldInspectorModal.tsx:77`.
- **Mitigation:** Hold `getSaveHandler` in a `latestGetSaveHandlerRef` inside `useWorldSheetSubEditor`, accept an optional explicit `store` parameter (used if registering `"campaign-world-lore"` from `useWorldInspectorState`, or call `dirtyRegistry.register` directly inside `useWorldInspectorState`), issue a monotonically increasing `token` per `register(id, entry)` call, and have `unregister()` delete only if `entries.get(id)?.token === token` (wired into Stages 1, 2, and 4).

### Trap 4: Two-Pass Pre-Flight Guard Requires Lazy `getSaveHandler()` Resolution
- **Problem:** In `worldInspectorActions.ts:422-462`, `saveWorldInspectorChanges` checks *both* `codexScheduleDirty && !codexScheduleSaveRef.current` AND `campaignMapDirty && !campaignMapSaveRef.current` **before** calling either `scheduleSave()` or `mapSave()`. If the registry wrapped `mapSaveRef` in an eager `async () => mapSaveRef.current!()`, `entry.save` would always look non-null and Pass 1 pre-flight would miss a `null` `mapSaveRef.current` until *after* `"codex-schedule"` already persisted to the backend. Separately, `WorldInspectorModal.tsx:237` currently passes `scheduleContext` even when `!isCampaignMode`.
- **Mitigation:** Model `WorldSheetSubEditorRegistration.getSaveHandler: () => (() => Promise<WorldSheetSaveResult>) | null`: `CampaignCharacterScheduleTab` passes `() => scheduleSaveRef.current`, and `WorldInspectorMapTab` passes `() => { const fn = mapSaveRef.current; return fn ? async () => ({ ok: await fn() }) : null; }`. `saveAllDirty({ onFocusTab, filter })` runs Pass 1 resolving `entry.getSaveHandler()` for every matching dirty entry (focusing `entry.tab` and returning `entry.missingHandlerError` on `null` *before* calling any saver), then Pass 2 awaits each resolved handler sequentially in ascending `priority` order (`codex-schedule: 10`, `campaign-map: 20`). Also pass `scheduleContext={s.isCampaignMode ? { ... } : undefined}` in `WorldInspectorModal.tsx` so non-campaign modes never register `"codex-schedule"` (wired into Stages 1, 2, and 4).

### Trap 5: Global Search Filtering, Clearing & Bypassing `useWorldCodexState` Handlers
- **Problem:** Three subtle search paths in `WorldCodexTab.tsx` / `useWorldCodexState.ts` bypass naive click-only guards:
  1. `WorldCodexTab.tsx:117,120,130,210,211-220` directly invoke `s.setGlobalQuery(...)` and `s.setActiveSection(null)` inline instead of going through guarded `useWorldCodexState` methods.
  2. When `activeSection === null`, clearing `globalQuery` makes `isTwoPaneMode` false (`useWorldCodexData.ts:166-167`), flipping back to the Hub and unmounting `CampaignCharacterScheduleTab`.
  3. Typing a query that filters out the active character triggers the auto-select `useEffect` (`useWorldCodexState.ts:314-335`), overwriting `selectedEntryKey` and unmounting `CampaignCharacterScheduleTab`.
- **Mitigation:** Replace all `5` direct setter calls in `WorldCodexTab.tsx` with guarded handlers from `useWorldCodexState` (`handleGlobalQueryChange`, `handleClearGlobalSearch`, `handleSearchAllFromCategory`), gate emptying `globalQuery` when `activeSection === null` through `guardCodexNavigation({ leavingTwoPane: true })`, and skip auto-select/auto-deselect mutations in `useWorldCodexState.ts:314-335` while `hasUnsavedCodexEditor` is `true` (wired into Stage 3).

### Trap 6: Incoming `externalFocusRequest` Stale-Refire & Dirty-Transition Loop
- **Problem:** `useWorldCodexState.ts:197-281` has `[externalFocusRequest, loreNodes]` dependencies. Naively adding `hasUnsavedCodexEditor` or guarding without deduplicating `externalFocusRequest.nonce` causes edits to `loreNodes` or flipping `hasUnsavedCodexEditor` `false -> true` (or cancelling the guard) to re-fire an old `externalFocusRequest` and open unwanted confirmation dialogs.
- **Mitigation:** Track `lastHandledExternalFocusNonceRef = useRef<number | null>(initialCodexFocus?.nonce ?? null)`, ignore `externalFocusRequest` when `externalFocusRequest.nonce === lastHandledExternalFocusNonceRef.current`, read `hasUnsavedCodexEditor` and `selectedEntryKey` via latest-value refs inside the effect, resolve `nextEntryKey` for the request (`character:...`, `persona:...`, `mechanics:...`, `location:...`, or `loreId`), skip guarding if `nextEntryKey === currentEntryKey`, and mark `lastHandledExternalFocusNonceRef.current = externalFocusRequest.nonce` once processed (wired into Stage 3).

### Trap 7: False Positives on Same-Character Subtabs, Mobile `← Back`, and Top-Level Modal Tabs
- **Problem:** Overly aggressive guarding would block legitimate non-destructive transitions:
  - Switching subtabs (`Bio` / `Current` / `Inventory` / `Memories` / `Schedule`) within the same selected character preserves `CampaignCharacterScheduleTab` state (`display: isActive ? undefined : "none"`), so edits are NOT lost.
  - Clicking mobile `Back to list` only switches CSS class `.codex-two-pane--mobile-list` without unmounting `CodexDetailPane`.
  - Switching top-level `WorldInspectorModal` tabs (`Codex` <-> `Map` <-> `Settings`) keeps `WorldCodexTab` mounted (`style={{ display: isActive ? "flex" : "none" }}`) and actually helps users inspect Map locations while editing a Schedule.
- **Mitigation:** Scope the Codex item-switch leave guard strictly to entry/section/hub/two-pane exits via pure `shouldGuardCodexNavigation(...)` (`nextEntryKey !== currentEntryKey || leavingTwoPane`) while letting same-entry subtabs, mobile CSS list toggles, and top-level `WorldInspectorModal` tab switches pass unblocked (wired into Stages 1, 3, and 4).

### Trap 8: Stacked Escape / Browser Back Priority Between Guard & Modal
- **Problem:** `WorldInspectorModal` registers `"world-inspector"` (priority `0`), `"world-sheet-map-return"` (priority `10`), and `"world-export-dialog"` / `"world-reimagine-modal"` (priority `15`), AND handles document-level `Escape` in `useModalDialog` (`WorldInspectorModal.tsx` -> `useWorldInspectorState.ts:430-440`). When `<NavigationGuardModal>` (`role="dialog"`) renders inside `WorldCodexTab`, pressing `Escape` or Browser Back must dismiss the leave guard first without bubbling to `WorldInspectorModal` or discarding the draft.
- **Mitigation:** Reuse `<NavigationGuardModal>` — `useModalDialog` (`frontend/src/hooks/useModalDialog.ts:76-87`) maintains a module-level `openDialogStack` so rendering `<NavigationGuardModal>` pushes itself on top and intercepts `Escape -> onCancel` cleanly without needing cross-component `pendingCodexNav` lifting into `WorldInspectorModal` — and pair it with `useOverlayBackHandler({ id: "codex-item-leave-guard", isOpen: Boolean(pendingCodexNav), priority: 25, onClose: cancelPendingCodexNav })` for Browser Back priority above `0`/`10`/`15` (wired into Stage 3).
