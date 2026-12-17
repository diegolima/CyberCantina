---
feature: map-move-split-button
target_version: 0.141.0
document_type: plan
status: completed
last_updated: 2026-12-17
---

# Implementation Plan
## Map Movement Split Button & Right-Pane Exits Consolidation

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/map-move-split-button` (`feat/map-move-split-button`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Pure Pathing, Movement Resolver & Shared Turn Payload Helpers
*(Strict `arch:check` leaf rule: `src/utils/*` may depend only on `src/types/` and sibling `src/utils/`.)*

- [x] Export `computeEdgeRoutingWeight`, `compareStringTuples`, `HeapItem`, and `compareHeapItems` from `frontend/src/utils/fastTravelRouting.ts` without altering existing Fast Travel behavior.
- [x] Update `frontend/src/utils/partyHelpers.ts`:
  - Extend `formatQuickExitMessage(nb, hasCoLocatedParty, towardDestinationName?)` to emit `", making my way toward <Target>."` / `", making our way toward <Target>."` when `towardDestinationName` is supplied.
  - Keep `getLocationOverridePrimaryLabel(hasCoLocatedParty)` unchanged.
- [x] Update `frontend/src/utils/fastTravelHelpers.ts`:
  - Add `subscribeFastMoveExitsPreference(listener)` notified by `saveFastMoveExitsPreference` (plus `window` `"storage"` listener) so `ChatStage` and `LiveInspector` stay synchronized.
  - Extract shared `buildQuickExitTurnPayload(...)` (preserving raw `nb.is_blocked || (nb.obstacles?.length ?? 0) > 0 ? "auto" : "disabled"` for `diceMode`, optional `fastTravelEdgeId`, and optional `towardDestinationName`) and `buildTravelToTurnPayload(...)`.
- [x] Create `frontend/src/utils/mapMovementResolver.ts`:
  - Implement `computeRelaxedRouteFirstHop(...)`: Dijkstra relaxing **only** `visitedIds` and `MAX_FAST_TRAVEL_HOPS` while strictly enforcing revealed-edge checks (`isMovementEdgeRevealed`) and `resolvePlayerMapEdgeAccess(...).traversable`, using `computeEdgeRoutingWeight` and `compareHeapItems`. Also detect unrevealed-secret-only paths (surfaced solely when `unlockLore === true`).
  - Implement `resolveMapMoveAction(...)`: inspects **all** matching edges from `activeLoc.id` to `targetLocationId` in `bundle.neighbor_locations` (and `visible_edges`), preferring revealed accessible → revealed blocked → unrevealed secret; handles `isEditingTurn`, `isExitFastTravelCueEligible` (with `hasClientBypass: false`), `effectiveAccess.status === "blocked"` Lock cues, distant Fast Travel (`⚡ Travel Here` + `~Nm · K hops` even when `Fast Move` is OFF), distant fallback (`Head Toward (via <Next Hop>)` + reason tooltip), and unreachable/secret disabled states with zero Player Mode anti-radar leaks.

---

## Stage 2: Unified Split Button Component & Styles
- [x] Upgrade `frontend/src/components/inspector/LocationOverrideButton.tsx` in place (preserving legacy override-only mode when `moveAction` is omitted, and rendering split mode when `moveAction` is passed):
  - Independent `primaryDisabled` (`isMoveBusy || isPending || !moveAction.canExecute`) and `overrideDisabled` (`disabled`) on the two sibling `<button>` elements.
  - Primary half: dynamic icon (`Zap`, `Navigation`, `CornerUpRight`, `Lock`, `EyeOff`, `Ban`), full vs. `compact` label (`Go Here` / `Go`, `Travel Here`, `Head Toward (via <Next Hop>)`, `Unavailable` / `Secret Passage`), optional compact ETA, and descriptive tooltip.
  - Chevron half: renders the flat `Override (Teleport)` menu via `createPortal(..., document.body)` (guarded by `typeof document !== "undefined"`), positioned via `getBoundingClientRect()` with `menuPlacement?: "down" | "up"` auto-flip and viewport horizontal clamping, closing on scroll/resize/outside-click/Escape:
    - Solo: `Move Scene Here (Override)`
    - Co-located party: `Move Party Here`, `Move Alone`, and `Move Selected…` (inline companion checklist)
- [x] Update `frontend/src/styles/13a-parties-and-map-search.css` and `frontend/src/styles/06a-inspector-panel-and-lore.css`:
  - Add `.location-override-split--inline`, fixed portal `.location-override-menu--portal` positioning/z-index, `.location-override-menu-header`, `.location-override-eta`, `.location-override-primary--fast`, and `.location-override-primary--blocked` in `13a-parties-and-map-search.css`.
  - Remove dead `.exit-pill` rules from `06a-inspector-panel-and-lore.css` while **preserving `.exits-toggle`** (used by `ContextHealthModal.tsx`).

---

## Stage 3: Wire Composer/Inspector Sync, Minimap, Cluster Preview & Remove Right-Pane Exits
- [x] Update `frontend/src/components/chat/hooks/useTurnSubmission.ts`:
  - Sync `fastMoveEnabled` via `subscribeFastMoveExitsPreference` and construct payloads via `buildQuickExitTurnPayload` / `buildTravelToTurnPayload`.
- [x] Update `frontend/src/components/ChatStage.tsx`, `frontend/src/components/chat/chatHelpers.tsx`, and `frontend/src/components/AppAuthenticatedWorkspace.tsx`:
  - Expose `onEditingTurnChange?: (isEditing: boolean) => void` from `ChatStage.tsx` into `AppAuthenticatedWorkspace.tsx`.
  - Pass `onSendTurn`, `isTurnBusy` (`isCampaignMutatingLocked || turnActions.isStreaming || turnActions.isPhase4Running`), and `isEditingTurn` from `AppAuthenticatedWorkspace.tsx` into `LiveInspector`.
- [x] Create `frontend/src/components/inspector/useInspectorMapMovement.ts`:
  - Subscribe to `subscribeFastMoveExitsPreference`, compute `travelReachability` and `travelUnavailableReason`, resolve `MapMoveController` (`resolveAction`, `executeMove` with `{ fromFullMap: true }` dirty-edit guard via `requestFullMapClose` / `forceCloseFullMap` / `pendingFullMapAfterCloseRef`, `isMoveBusy`).
- [x] Update `frontend/src/components/LiveInspector.tsx`:
  - Remove `showExits` / `setShowExits` (`usePersistentState("map.exits", false)`).
  - Wire `useInspectorMapMovement(...)` and pass `mapMove` to `InspectorLocationCard` and `SpatialTopologyView` (staying `<= 800 LOC`).
- [x] Update `frontend/src/components/inspector/InspectorLocationCard.tsx`:
  - Remove `showExits`, `setShowExits`, and the collapsible `Exits (N)` button/list (dropping `< 800 LOC`).
  - Pass `moveAction` / `onExecuteMove` / `isMoveBusy` into `LocationOverrideButton` in the selected location card.
  - Add keyboard focus & activation (`tabIndex={0}`, `role="button"`, `aria-label`, `Enter`/`Space` `onKeyDown`) to minimap SVG active/neighbor/cluster `<g>` nodes.
  - Pass `bundle`, `onKnockExit`, and `mapMove` into `MiniMapClusterPreview`.
- [x] Update `frontend/src/components/inspector/MiniMapClusterPreview.tsx`:
  - Extend `MiniMapClusterPreviewProps` with `bundle`, `onKnockExit`, and `mapMove`.
  - Replace override-only `LocationOverrideButton` with compact split mode (`Go` / `⚡ Go` + `▾`).
  - Add `Knock` button parity on blocked exits using `isNeighborVisibleAndBlocked` and `onKnockExit`.
- [x] Update affected test files (`responsiveCampaignPanels.test.tsx`, `miniMapClusters.test.tsx`, `offscreenCharacterVisibilityUi.test.tsx`, `mobileCampaignUx.test.tsx`, `minimapDblClickExpand.test.tsx`, `thresholdInteractionsUi.test.tsx`) to remove obsolete `showExits`/`setShowExits` props and right-pane `Exits` assertions.

---

## Stage 4: Wire Full Map Drawer, Mobile Peek Bar & Auto-Close Guard
- [x] Update `frontend/src/components/SpatialTopologyView.tsx` and `frontend/src/components/map/drawer/drawerTypes.ts`:
  - Accept compact `mapMove?: MapMoveController` prop (staying `<= 800 LOC`) and thread it through `TopologyDetailsRegion` and `MapDetailsDrawer`.
- [x] Update `frontend/src/components/map/MapDetailsDrawer.tsx` and `frontend/src/components/map/drawer/LocationInspectorForm.tsx`:
  - Replace override-only `LocationOverrideButton` in `LocationInspectorForm.tsx` with `mapMove`-backed split mode (Full Map auto-closes on in-character move via `mapMove.executeMove(..., { fromFullMap: true })`, keeps modal open on Override).
- [x] Update `frontend/src/components/map/view/TopologyDetailsRegion.tsx`:
  - Gate the mobile peek bar split button on `isSelectedLocSavedInDb`, wire `mapMove`, and pass `menuPlacement="up"`.

---

## Stage 5: In-App Codex Mechanics Sync, Budget Ratchet & Verification Suite
- [x] Update all 3 affected topics in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-containers-hierarchy`, `spatial-links-travel`, `manual-overrides`).
- [x] Regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Add dedicated unit & render tests (`frontend/src/utils/__tests__/mapMovementResolver.test.ts` and `frontend/src/components/inspector/__tests__/locationMoveSplitButton.test.tsx`).
- [x] Update `frontend/src/components/__tests__/partyUi.test.tsx` to cover both legacy override-only mode and split move+override mode.
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and `backend/.venv/bin/python scripts/generate_arch_docs.py`.

---

## Verification Matrix (All Run Inside `.worktrees/map-move-split-button`)
- [x] `npm --prefix frontend run lint`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `(cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check)`
- [x] `backend/.venv/bin/pytest backend/tests`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Wiki Updates (`../cybercantina-wiki`, Deferred to Merge Step)
- `Live-Inspector-Map-and-Timeline.md`: Document the unified map movement split button (1-hop `Go Here` / `⚡ Fast Move`, Full Map `⚡ Travel Here` and `Head Toward (via <Next Hop>)` fallback, and chevron `Override (Teleport)` menu with solo/party options), minimap keyboard navigation, cluster `Knock`, and removal of the right-pane `Exits` accordion.
- `Playing-Directing-and-Mechanics.md`: Update Quick Exits / Fast Travel / Map Movement guidance to note map-initiated movement and distant fallback stepping, and reference Composer `Exits (N)` as the single exits list.
- `First-Campaign-and-Interface-Tour.md`: Update the Live Inspector walkthrough to remove references to the right-pane `Exits` list and describe the new map action split button.
