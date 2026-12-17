---
feature: map-move-split-button
target_version: 0.141.0
document_type: review
status: completed
last_updated: 2026-12-17
---

# Pre-Implementation Architectural Review
## Map Movement Split Button & Right-Pane Exits Consolidation

**Status:** Completed (`0.141.0`)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Split-Button Primary Disabled vs. Chevron Enabled
- **Trap:** Binding one shared `disabled` boolean to both halves of the split button would lock out GM `Override (Teleport)` whenever the primary movement button is disabled (e.g., undiscovered secret passage, unreachable distant room, editing an earlier turn, or turn streaming).
- **Mitigation:** Keep `primaryDisabled` (`isMoveBusy || !moveAction.canExecute`) and `overrideDisabled` (`isOverriding || isMutatingLocked`) strictly independent on the two sibling `<button>` elements inside `.location-override-split-group`.

### 2. Scroll-Container Clipping, Inline Flex Width & Mobile Peek Bar Clipping
- **Trap:**
  - `frontend/src/styles/06a-inspector-panel-and-lore.css:281` defines `.minimap-cluster-list { max-height: 220px; overflow-y: auto; }`, and `.inspector-scroll-inner` also scrolls. Any `position: absolute` dropdown rendered inside `.minimap-cluster-row` or `.inspector-card` gets clipped vertically/horizontally by scroll containers or clips off the bottom edge inside `.map-mobile-peek-bar` (`TopologyDetailsRegion.tsx`).
  - `frontend/src/styles/13a-parties-and-map-search.css:58` sets `.location-override-split { width: 100%; }`, which stretches aggressively inside inline flex headers (`.inspector-preview-actions` and `.minimap-cluster-row-head`) and crushes location names.
- **Mitigation:**
  - Render the open `.location-override-menu` via `createPortal(..., document.body)` (guarded by `typeof document !== "undefined"` for Node-only Vitest SSR) using `position: fixed` coordinates measured from `containerRef.current.getBoundingClientRect()`. Flip upward automatically when `menuPlacement === "up"` (set on `.map-mobile-peek-override` in `TopologyDetailsRegion.tsx`) or when remaining viewport height below the trigger is insufficient, clamp horizontally within the viewport, and close on scroll/resize/outside-click/Escape.
  - Add `.location-override-split--inline` (`width: auto; max-width: 100%;`) in `13a-parties-and-map-search.css` for inline action rows (`.inspector-preview-actions`, `.minimap-cluster-row-head`, `.map-mobile-peek-override`) while preserving full-width behavior in `LocationInspectorForm.tsx`.

### 3. Unsaved New Location Guard Missing in Mobile Peek Bar
- **Trap:** `LocationInspectorForm.tsx:236` guards its button with `isLocationSavedInDb` (`!selectedLocation.id.startsWith("new_")`), whereas `TopologyDetailsRegion.tsx:497-502` currently omits `isLocationSavedInDb`, allowing movement/override attempts against unsaved draft locations on mobile.
- **Mitigation:** Pass `isLocationSavedInDb` into `TopologyDetailsRegion.tsx` (already computed in `MapDetailsDrawer.tsx` / `SpatialTopologyView.tsx`) and gate the mobile peek bar split button on `isLocationSavedInDb`, matching `LocationInspectorForm.tsx`.

### 4. GM Mode Secret-Only Neighbor Shadowing, `Knock` Separation & Anti-Radar Leaks
- **Trap:**
  - In GM Mode (`unlock_lore = true`), `bundles.py` includes unrevealed secret edges in `bundle.neighbor_locations`, and `buildAllImmediateNeighbors` deduplicates by `destination.id` keeping only the first edge. If both an unrevealed secret edge and a revealed normal edge connect `A -> B`, checking only `selectedNeighbor` could wrongly mark `B` as an undiscovered secret passage (or vice versa).
  - Conversely, in Player Mode (`unlock_lore = false`), labeling a disabled button `"Undiscovered secret passage"` would leak hidden topology.
  - `isNeighborVisibleAndBlocked` (`knockSlashHelpers.ts:53`) intentionally returns `true` for blocked secret edges in GM Mode (`unlock_lore = true`) while primary move gating must block unrevealed secret passages in GM Mode.
- **Mitigation:**
  - In `resolveMapMoveAction`, examine **all** matching edges from `activeLoc.id` to `targetLocationId` in `bundle.neighbor_locations` (and `visible_edges`) against `isMovementEdgeRevealed`, preferring: (1) revealed accessible edge → (2) revealed blocked edge → (3) unrevealed secret edge. Only classify a 1-hop neighbor as `"Undiscovered secret passage"` when **zero** revealed edges reach it.
  - Guard all `"Undiscovered secret passage"` copy behind `unlockLore === true`; when `unlockLore === false`, always emit `"No known route"` (matching `fastTravelRouting.ts`).
  - Keep `Knock` strictly driven by `isNeighborVisibleAndBlocked` in both `InspectorLocationCard.tsx` and `MiniMapClusterPreview.tsx` without altering `knockSlashHelpers.ts`.

### 5. Effective Access vs. Raw `nb.is_blocked` & Composer Boundary
- **Trap:**
  - `useTurnSubmission.ts:427` computes `diceMode` from raw `nb.is_blocked || (nb.obstacles?.length ?? 0) > 0 ? "auto" : "disabled"` (asserted by `fastTrackExits.test.tsx`, and allowed by `backend/app/engine/fast_travel.py:174` because only `"forced"` blocks Fast Move). Meanwhile, UI Lock cues and relaxed-route traversability must use effective access (`resolvePlayerMapEdgeAccess(...).status === "blocked"`) so unlocked/keyed doors do not falsely display a Lock icon.
  - `LiveInspector` is a sibling of `ChatStage` and does not own composer draft text, staged prose guidance, whispers, forced dice, or `nextTurnRouteOverride`; `resolveMapMoveAction` must not depend on `hasClientBypass` from `ChatStage`.
  - `resolveOriginFastTravelBlockReason` requires `isEditingTurn: boolean`, which currently lives inside `ChatStage.tsx:122` and is not exposed to `LiveInspector`.
- **Mitigation:**
  - Keep `buildQuickExitTurnPayload` preserving raw `nb.is_blocked || (nb.obstacles?.length ?? 0) > 0` for `diceMode`, while UI Lock badges and relaxed pathfinding strictly read `resolvePlayerMapEdgeAccess`.
  - Omit `hasClientBypass` from `resolveMapMoveAction` (fixed `false` for map-initiated turns) and dispatch map turns directly via `turnActions.handleSendTurn` (mirroring `onKnockExit`), leaving composer drafts/choices/route overrides untouched.
  - Add `onEditingTurnChange?: (isEditing: boolean) => void` on `ChatStage.tsx` wired through `AppAuthenticatedWorkspace.tsx` into `LiveInspector.tsx` (`isEditingTurn?: boolean`) so primary map moves disable with `"Unavailable while editing"` during turn edits.

### 6. Fast Move Toggle Sync Across Sibling Panes (`ChatStage` vs. `LiveInspector`)
- **Trap:** `fastMoveEnabled` state currently lives inside `useTurnSubmission` (`ChatStage`), while `LiveInspector` is a sibling under `AppAuthenticatedWorkspace`. Toggling `Fast Move` in Composer Exits would leave `InspectorLocationCard` and `SpatialTopologyView` showing stale `⚡` cues until reload unless synchronized.
- **Mitigation:**
  - Add an in-memory subscriber set (`subscribeFastMoveExitsPreference`) in `frontend/src/utils/fastTravelHelpers.ts` notified whenever `saveFastMoveExitsPreference` runs (plus browser `storage` event support), and consume it in both `useTurnSubmission.ts` and `useInspectorMapMovement.ts`.

### 7. Full Map Dirty-Edit Guard on Auto-Close
- **Trap:** Auto-closing the Full Map modal directly with `setShowFullMap(false)` when a user clicks `Go` / `Travel` / `Head Toward` would silently discard unsaved map edits if `fullMapDirty` is true.
- **Mitigation:** Route Full Map in-character moves through a wrapper inside `useInspectorMapMovement.ts` / `LiveInspector.tsx`: if `!fullMapDirty`, call `forceCloseFullMap()` and immediately invoke the move; if `fullMapDirty`, store the move callback in `pendingFullMapAfterCloseRef.current` and invoke `requestFullMapClose()` so the user sees `"Discard unsaved map changes?"` first. GM Override keeps the Full Map open as specified.

### 8. Code-Size Budgets (`scripts/check_code_budgets.py`: `<= 800 LOC` TS/TSX, `<= 900 LOC` CSS)
- **Trap:**
  - `SpatialTopologyView.tsx` is at **800 / 800 LOC** (0 spare lines), `LiveInspector.tsx` is at **792 / 800 LOC** (8 spare lines), `InspectorLocationCard.tsx` is at **829 LOC** (in `scripts/code_budget_baseline.json`), and `06a-inspector-panel-and-lore.css` is at **892 / 900 LOC** (8 spare lines).
  - Removing `.exits-toggle` from `06a-inspector-panel-and-lore.css` would break `ContextHealthModal.tsx:797`.
- **Mitigation:**
  - Extract `frontend/src/components/inspector/useInspectorMapMovement.ts` to own `fastMoveEnabled` subscription, `computeFastTravelReachabilityMap`, `resolveOriginFastTravelBlockReason`, `resolveMoveAction`, and the Full Map dirty-guard wrapper—keeping `LiveInspector.tsx` net-neutral or smaller (removing `showExits`/`setShowExits`).
  - Pass a single compact `mapMove?: MapMoveController` prop into `SpatialTopologyView.tsx` → `TopologyDetailsRegion.tsx` → `MapDetailsDrawer.tsx` → `LocationInspectorForm.tsx`, reclaiming any extra lines in `SpatialTopologyView.tsx` so it stays strictly `<= 800 LOC`.
  - Removing the right-pane `Exits (N)` block (~65 LOC) drops `InspectorLocationCard.tsx` well under 800 LOC; ratchet the resolved baseline entry with `scripts/check_code_budgets.py --ratchet` in Stage 5.
  - Place all new split-button / portal-menu CSS in `13a-parties-and-map-search.css` (545 / 900 LOC); remove dead `.exit-pill` rules from `06a-inspector-panel-and-lore.css` while preserving `.exits-toggle` for `ContextHealthModal.tsx`.

### 9. Node-Only Vitest, Clean-Room `tsc`, & Backward-Compatible `LocationOverrideButton`
- **Trap:** Vitest runs in Node without `jsdom` or `@types/node`. Upgrading `LocationOverrideButton.tsx` in place must not break existing override-only callers or `partyUi.test.tsx:303-325` / `partyHelpers.test.ts:71-73`, and removing `showExits`/`setShowExits` from `InspectorLocationCardProps` immediately affects 6 test files (`miniMapClusters.test.tsx`, `offscreenCharacterVisibilityUi.test.tsx`, `mobileCampaignUx.test.tsx`, `minimapDblClickExpand.test.tsx`, `thresholdInteractionsUi.test.tsx`, `responsiveCampaignPanels.test.tsx`).
- **Mitigation:**
  - Keep `mapMovementResolver.ts` pure TypeScript with zero DOM/Node imports, guard `createPortal(..., document.body)` with `typeof document !== "undefined"`, and test UI via `ReactDOMServer.renderToStaticMarkup`.
  - Upgrade `LocationOverrideButton.tsx` in place with optional `moveAction?: ResolvedMapMoveAction`, `onExecuteMove?: () => void`, `isMoveBusy?: boolean`, and `menuPlacement?: "down" | "up"` so legacy override-only rendering stays intact when `moveAction` is omitted.
  - Update the 6 affected test files atomically in Stage 3 alongside removing `showExits`/`setShowExits` so `tsc` and `vitest` remain green after every stage.
  - Verify with `npx tsc --typeRoots ./node_modules/@types --noEmit` and `npm --prefix frontend run arch:check` (verifying `src/utils/` has zero upward imports).

### 10. Codex Game Mechanics & Wiki Drift
- **Trap:** `mechanicsCatalog.ts` (`spatial-containers-hierarchy`, `spatial-links-travel`, `manual-overrides`) and `backend/app/reference/game_mechanics_catalog.json` currently tell users to *"browse every route in Exits"* from the minimap and describe map actions solely as Scene Location Overrides; `mechanics:check` fails CI if the JSON drifts.
- **Mitigation:** Update all three topics in `mechanicsCatalog.ts`, regenerate `game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`, verify with `mechanics:check`, and record planned `../cybercantina-wiki` edits in `PLAN.md` for merge time.
