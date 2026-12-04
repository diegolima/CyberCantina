---
feature: map-topology-editor-decomposition
epic: codebase-modularization-and-budgets
github_issue: 9
target_version: 0.78.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## Map Topology Editor Decomposition

**Status:** Completed (`0.78.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#9](https://github.com/diegolima/CyberCantina/issues/9)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Six interconnected frontend Map Topology Editor modules are currently oversized monoliths tracked in `scripts/code_budget_baseline.json` (`16,249` combined LOC):

1. **`frontend/src/components/map/spatialConsistency.ts` (`2,421 LOC`):**
   - Mixes anchor/compass utilities and diagnostic types (`L24–265`), recursive scoped Cholesky layout & virtual portal offset reduction (`L266–1816`), implied link geometry estimation (`L1817–2083`), and full spatial consistency & reconciliation planning (`L2084–2421`).
2. **`frontend/src/components/map/useTopologyMutations.ts` (`2,262 LOC`):**
   - Combines 6 exported pure snapshot transforms (`L55–350`), Graph auto-sync commit wrapper (`commitGraphWithConsistencyAutoSync`), standalone/location/container CRUD + move/convert/delete guards, hub collision & portal prompt flows, empty-canvas link/node creation, and bidirectional edge/slot/reconciliation mutations inside a single `1,864 LOC` React hook.
3. **`frontend/src/components/map/MapDialogs.tsx` (`2,374 LOC`):**
   - Bundles five modal dialogs (`PassageHubCollisionModal`, `EmptyCanvasCreateModal`, `GroupIntoContainerModal`, `StandaloneContainerCreateModal`, `MapIconBrowserModal`) plus `MapContextMenu` into one file, with `EmptyCanvasCreateModal` alone spanning `766 LOC` (`L242–1008`).
4. **`frontend/src/components/map/MapDetailsDrawer.tsx` (`2,879 LOC`):**
   - Mixes internal `MapIconPicker` (`L218–656`), `MapEntityImageSection` (`L657–1001`), `useMagicWand` + async selection staleness refs, external ghost portal branch (`L1311–1571`), container supernode branch (`L1572–1959`), and a `920 LOC` location branch (`L1960–2879`) with anchor picker, role toggles, prose fields, GM routes, media, and actions.
5. **`frontend/src/components/map/SpatialTopologyCanvas.tsx` (`3,562 LOC`):**
   - Concentrates touch/mouse pinch-zoom/pan/tap-vs-drag gesture state, edge hover timers, inline edge editor state, rendered edge projection (`L728–1016`), SVG Layer 1 edges, Layer 2 distance badges, Layer 3 containers + locations (`1,031 LOC`) + ghost nodes, Layer 4 hover quick-delete `"X"`, GM movement route overlays, and all screen-space HTML overlays (legend, FABs, inline distance editor, preview banners).
6. **`frontend/src/components/SpatialTopologyView.tsx` (`2,751 LOC`):**
   - Mixes 16 re-exported projection symbols, graph/undo state, derived reachability/consistency/footprint projections, pan/zoom/center/focus handlers, auto-layout & reconciliation preview handlers, save/persistence/keyboard shortcut handlers, all modal mounts, desktop drawer vs. mobile peek bar + bottom sheet (`L2436–2751`), and the canvas workspace container.

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `spatialConsistency.ts` into `components/map/consistency/`** (`<= 80 LOC` facade, every module `<= 800 LOC`, targeting `<= 650 LOC`).
2. **Decompose `useTopologyMutations.ts` via `topologySnapshotOps.ts` + `components/map/mutations/`** (`<= 300 LOC` coordinator, every module `<= 800 LOC`, targeting `<= 650 LOC`).
3. **Decompose `MapDialogs.tsx` into `components/map/dialogs/`** (`<= 80 LOC` barrel facade, every module `<= 800 LOC`, targeting `<= 650 LOC`).
4. **Decompose `MapDetailsDrawer.tsx` into `components/map/drawer/`** (`<= 350 LOC` coordinator, every module `<= 800 LOC`, targeting `<= 650 LOC`).
5. **Decompose `SpatialTopologyCanvas.tsx` into `components/map/canvas/`** (`<= 450 LOC` coordinator, every module `<= 800 LOC`, targeting `<= 650 LOC`).
6. **Decompose `SpatialTopologyView.tsx` into `components/map/view/`** (`<= 680 LOC` orchestrator, every module `<= 800 LOC`, targeting `<= 650 LOC`).
7. **Baseline Removal & Unit Coverage:** Remove all 6 monoliths from `scripts/code_budget_baseline.json` via `--ratchet`, add direct Node Vitest unit tests + SSR parity checks in `mapTopologyDecomposition.test.tsx`, and pass `--strict-ratchet`, `arch:check`, `css:audit`, `build`, `vitest`, `generate_arch_docs.py --check`, and backend checks.

### Non-Goals
- Changing any visual appearance, SVG paint order, pointer gesture thresholds, CSS class names, `data-testid` attributes, inline distance editor UX, keyboard shortcut behavior, undo semantics, or API/callback signatures.
- Modifying untouched grandfathered baseline files (`frontend/src/components/map/topologyProjection.ts` [`1,863 LOC`], `frontend/src/components/map/MapLinkInspectorSection.tsx` [`1,223 LOC`], `frontend/src/components/map/MapPropsSection.tsx` [`987 LOC`], `frontend/src/components/world/WorldInspectorModal.tsx` [`2,219 LOC`]), exempted static `mapIcons.ts`, or CSS partials.
- Introducing `jsdom` or `@testing-library/react`; keep CyberCantina's Node-only Vitest setup.

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `spatialConsistency.ts` -> `components/map/consistency/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`), structured as a strict acyclic 5-module DAG so mutually recursive scope solver functions never split across module boundaries:
1. `frontend/src/components/map/consistency/typesAndAnchors.ts`: `COMPASS_UNIT_VECTORS`, solver tuning constants (`LAMBDA_GEO`, `LAMBDA_LOCK`, `TIKHONOV_EPS`, `MAX_ACTIVE_SET_ITERS`, `MAX_RECURSIVE_DEPTH`, `MAX_COMPASS_SECTOR_DEG`, `MIN_COMPASS_COS`), all exported types/interfaces (`ConsistencyIssueKind`, `EdgeConsistencyDiagnostic`, `AnchorResolution`, `ReconciliationAdjustment`, `ConsistencyReport`, `WorldConsistencySummary`, `ConsistencyAnalysisOptions`, `AnchorCandidateGroup`, `ImpliedEdgeGeometry`, `ExistingLinkSuggestion`), `vectorToCompass`, `formatSuggestedDistanceLabel`, `normalizeEdgeDistanceMode`, `normalizeEdgeIsVertical`, `getEffectiveCompass`, `isValidSpatialAnchor`, `getValidAnchorCandidates`, `getContainerAncestors`, `findLowestCommonContainer`, `longitudinalTolerance`, `lateralTolerance`.
2. `frontend/src/components/map/consistency/scopeReduction.ts`: `ReducedPair`, `VirtualPortalOffset`, `ScopedSolverContext`, `solveSpdCholesky`, `getVisibleEdges`, `getSecretHiddenAnchorLocationIds`, `resolveChildContainerMap`, `buildReducedPairsForScope` (excludes `computeChildPortalOffsets` so no cycle forms with `scopeLayoutSolver.ts`).
3. `frontend/src/components/map/consistency/basisAndReconciler.ts`: `solveReconciliationInternal` (leaf Cholesky solver depending only on `scopeReduction.ts` and `typesAndAnchors.ts`) + `solvePriorityBasisPositions`.
4. `frontend/src/components/map/consistency/scopeLayoutSolver.ts`: Self-contains the entire mutually recursive scope solver cycle (`computeChildPortalOffsets`, `countChildBoundaryIssues`, `solveSingleScopePass`, `solveScopeLayoutInternal`) so no runtime cycle crosses module boundaries.
5. `frontend/src/components/map/consistency/diagnosticsAndGeometry.ts`: `estimateImpliedEdgeDistance`, `suggestExistingLinkGeometry`, `analyzeSpatialConsistency`, `computeReconciliationPlan`, `analyzeWorldConsistencySummary`.
- `frontend/src/components/map/spatialConsistency.ts` (`<= 80 LOC`): Thin compatibility re-export facade exposing every existing public type, constant, and function identically.

### FR-2: Pillar 2 — `useTopologyMutations.ts` -> `topologySnapshotOps.ts` + `components/map/mutations/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`):
- `frontend/src/components/map/mutations/edgeSnapshotOps.ts` (~350 LOC): Pure bidirectional edge & slot helpers (`EdgePairPatch`, `applyAdjustmentsToEdges`, `reassignEdgeCompassSlot`, `normalizeObstacleList`, `normalizeTravelModeInput`, `resolveNodeConnectionEndpoint`, `buildBidirectionalEdgePair`, `resolveDefaultNewEdgeDistance`, `applyEdgePairPatchToEdges`, `canDeleteEdgePure`).
- `frontend/src/components/map/topologySnapshotOps.ts` (~420 LOC): Re-exports all public `edgeSnapshotOps.ts` symbols plus `sanitizeSnapshotAnchors`, extracted node/container snapshot transforms (`computeHubCollisionSnapshot`, `computeLocationToContainerSnapshot`, `computeGroupIntoContainerSnapshot`, `computeMoveOutSnapshot`), and pure guard evaluators (`canDeleteLocation`, `canDeleteContainer`, `canConvertLocation`, `canMoveOutToParent`).
- `frontend/src/components/map/mutations/useTopologyConnectionMutations.ts`: `executeDirectEdgeCreation`, `initiateConnection`, `handleConfirmPortalPrompt`, `handleConfirmHubCollision`, `handleConfirmEmptyCanvasCreate`, `handleLinkExistingFromEmptyCanvas`.
- `frontend/src/components/map/mutations/useTopologyEntityMutations.ts`: `patchLocation`, `patchContainer`, `resetCoordinates`, `availableContainerDepthsHere`, `commitStandaloneContainer`, `createStandaloneAt`, `handleConfirmStandaloneContainerCreate`, `handleConfirmGroupIntoContainer`, `executeImmediateContainerMove`, `canDeleteLocation`, `canDeleteContainer`, `canConvertLocation`, `canMoveOutToParent`, `handleDeleteLocation`, `handleDeleteContainer`, `handleConvertLocationToContainer`, `handleSetStartingLocation`.
- `frontend/src/components/map/mutations/useTopologyEdgeMutations.ts`: `handlePatchEdgePair`, `handleUpdateEdgeDistance`, `handleToggleEdgeBlocked`, `handleToggleEdgeSecret`, `handleUpdateEdgeLabel`, `handleReassignEdgeSlot`, `applyReconciliationAdjustments`, `canDeleteEdge`, `deleteEdgeIds`, `handleDeleteEdge`, `handleDeleteEdgeGroup`.
- `frontend/src/components/map/useTopologyMutations.ts` (`<= 300 LOC`): Re-exports all public pure helpers + `EdgePairPatch` + `UseTopologyMutationsParams`, owns `commitGraphWithConsistencyAutoSync`, composes the 3 focused mutation sub-hooks, and returns the exact unchanged object shape.

### FR-3: Pillar 3 — `MapDialogs.tsx` -> `components/map/dialogs/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`):
- `frontend/src/components/map/dialogs/PassageHubCollisionModal.tsx` (`PassageHubCollisionState`, `PassageHubCollisionModalProps`, `PassageHubCollisionModal`)
- `frontend/src/components/map/dialogs/EmptyCanvasLinkExistingSection.tsx` (existing-location search/filter list + source & target compass slot pickers split out from `EmptyCanvasCreateModal` so every dialog file remains `<= 650 LOC`)
- `frontend/src/components/map/dialogs/EmptyCanvasCreateModal.tsx` (`EmptyCanvasLinkState`, `ExistingLinkTargetOption`, `EmptyCanvasCreateModalProps`, `EmptyCanvasCreateModal`)
- `frontend/src/components/map/dialogs/GroupIntoContainerModal.tsx` (`GroupIntoContainerState`, `GroupIntoContainerModalProps`, `GroupIntoContainerModal`)
- `frontend/src/components/map/dialogs/StandaloneContainerCreateModal.tsx` (`StandaloneContainerCreateState`, `StandaloneContainerCreateModalProps`, `StandaloneContainerCreateModal`)
- `frontend/src/components/map/dialogs/MapContextMenu.tsx` (`ContextMenuTarget`, `MapContextMenuState`, `MapContextMenuProps`, `MapContextMenu`)
- `frontend/src/components/map/dialogs/MapIconBrowserModal.tsx` (`MapIconBrowserModalProps`, `MapIconBrowserModal`)
- `frontend/src/components/map/MapDialogs.tsx` (`<= 80 LOC`): Thin re-export barrel preserving all existing exports (`useTopologyPointerDrag.ts`, callers, and tests require zero import changes).

### FR-4: Pillar 4 — `MapDetailsDrawer.tsx` -> `components/map/drawer/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`):
- `frontend/src/components/map/drawer/MapIconPickerPopover.tsx`: Icon picker trigger & category/search popover (`L218–656`).
- `frontend/src/components/map/drawer/MapEntityImageSection.tsx`: Reference image selector & upload section (`L657–1001`).
- `frontend/src/components/map/drawer/GhostPortalInspector.tsx`: Selected external ghost portal destination & outgoing portal links branch (`L1311–1571`).
- `frontend/src/components/map/drawer/ContainerInspectorForm.tsx`: Selected container supernode branch (`L1572–1959`), strictly preserving `MagicWandButton` scoping to Level 1 (`depth === 1`) Containers and omitting it on Levels 2–4, calling `onOpenLightbox` rather than duplicating `<ImageLightboxModal>`.
- `frontend/src/components/map/drawer/LocationInspectorFooterSections.tsx`: Footer of the location inspector branch (`L2567–2879`: external cross-boundary note, `MapPropsSection`, `MapLoreSection`, GM-mode movement routes box via `buildUnitMovementOverlays`, present characters/world media, and touch-accessible Location Actions) so `LocationInspectorForm.tsx` (`L1960–2566`) stays `<= 650 LOC`.
- `frontend/src/components/map/drawer/LocationInspectorForm.tsx`: Selected Level 0 Location inspector branch (`L1960–2566`), owning `nameDraft` + its `selectedLocation?.name` sync `useEffect`, preserving `MagicWandButton`, External Spatial Anchor picker (`data-testid="location-anchor-picker"`), role toggles, summary/sensory description/tags/starting message, `onOpenLightbox`, and delegating the footer to `LocationInspectorFooterSections`.
- `frontend/src/components/map/MapDetailsDrawer.tsx` (`<= 350 LOC`): Preserves `ContainerSupernodeStats`, `ExternalPortalEntry`, `MapDetailsDrawerProps`, `WorldPromptContext` type re-export, `MapDetailsDrawer`, `useMagicWand` wiring, `selectedLocIdRef` / `selectedContIdRef` / `selectedContDepthRef` staleness guards, and a single lifted `<ImageLightboxModal>` mount (`lightboxImage` state + `onOpenLightbox`); delegates edge pair/bundle to untouched `MapLinkInspectorSection` and remaining branches to `drawer/*`.

### FR-5: Pillar 5 — `SpatialTopologyCanvas.tsx` -> `components/map/canvas/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`):
- `frontend/src/components/map/canvas/canvasTypes.ts`: Internal canvas geometry/render model types (`RenderedEdgeModel`, hover/inline editor/gesture types) plus pure `buildRenderedEdgeModels` view-model builder (extracted from `L728–1016`, directly unit-testable in Node Vitest).
- `frontend/src/components/map/canvas/useCanvasPointerGestures.ts`: Wheel zoom, two-finger midpoint pinch-to-zoom, single-finger pan/tap-vs-drag, double-tap empty canvas, edge hover timeout bridge (`edgeHoverTimeoutRef`, `cancelEdgeHoverClear`, `enterEdgeHover`, `leaveEdgeHover`), inline edge editor open/commit/stepper logic (`selectRenderedEdge`, `openEdgeEditor`, `commitInlineEdgeEdit`, `stepInlineEdgeEdit`), and `toggleBadgeTimePreview`.
- `frontend/src/components/map/canvas/CanvasEdgesLayer.tsx`: Exports TWO components to preserve exact SVG paint order: `CanvasEdgesLayer` (Layers 1 & 2: `<g data-layer="edge-lines">` edge lines/hit-targets/rubber-band/port-reassign guide lines + `<g data-layer="edge-badges">` opaque distance badges omitting `· N` when `groupedCount <= 1`, mounted **before** `<CanvasNodesLayer />`) and `CanvasEdgeQuickDeleteLayer` (Layer 4: `<g data-layer="edge-quick-delete">` hover quick-delete `"X"` control rendered strictly when `mode === "editor" && !isMutatingLocked` on the top-right corner of distance badges with invisible hover bridge and zero full-line red recoloring, mounted **after** `<CanvasNodesLayer />` and **before** `<CanvasMovementOverlay />`).
- `frontend/src/components/map/canvas/CanvasLocationNodes.tsx`: Level 0 Location & Passage Hub nodes, selection/unreachable/opposite-port rings, portal diamond badge, anchor pin badge, character start badge, warning dot, name label halo, reciprocal port highlight, and 8 compass ports (separated so `CanvasNodesLayer.tsx` remains `<= 650 LOC`).
- `frontend/src/components/map/canvas/CanvasNodesLayer.tsx`: Layer 3 (`<g data-layer="nodes">`) wrapper rendering Child Container Supernodes (Levels 1–4), `<CanvasLocationNodes />`, and Shared External Ghost Nodes.
- `frontend/src/components/map/canvas/CanvasMovementOverlay.tsx`: GM-mode-only off-screen movement route lines and mid-edge transit pins.
- `frontend/src/components/map/canvas/CanvasHtmlOverlays.tsx`: Screen-space HTML overlays outside `<svg>` over `.map-canvas-wrap` (inline link distance editor `<div data-layer="inline-edge-editor">` with `.select()` on mount, `stopPropagation()` on pointer events, `e.preventDefault()` on stepper `onMouseDown`; mobile two-tap banner; drop target validation banner; auto-layout & reconcile preview bars; transient feedback pill; mobile top-left Undo/error pills; bottom-left legend / mobile FAB; bottom-right center & zoom pill).
- `frontend/src/components/map/SpatialTopologyCanvas.tsx` (`<= 450 LOC`): Exports `SpatialTopologyCanvasProps`, `SpatialTopologyCanvas`, coordinating refs, derived lookup memos, `useCanvasPointerGestures`, ordered SVG layers (`<CanvasEdgesLayer />` -> `<CanvasNodesLayer />` -> `<CanvasEdgeQuickDeleteLayer />` -> `<CanvasMovementOverlay />`), and `<CanvasHtmlOverlays />`.

### FR-6: Pillar 6 — `SpatialTopologyView.tsx` -> `components/map/view/`
Every file `<= 800 LOC` (targeting `<= 650 LOC`), with hooks initialized inside `SpatialTopologyView.tsx` in strict acyclic bottom-up order:
1. Core graph state (`draft`, `undoStack`) and derived projections (`projectedTopology`, `consistencyReport`, `fullMapCoords`, `visibleFootprints`, `ghostCoords`, `occupiedSlotsByLocId`) live in `SpatialTopologyView.tsx`.
2. `useTopologyMutations` executes before viewport & drag hooks and returns `patchContainer` plus all mutation handlers.
3. `frontend/src/components/map/view/useTopologyViewportAndFocus.ts`: Receives `patchContainer` for `handleMoveGhostNode`/`handleResetGhostCoords`; owns pan/zoom state & `panDragRef`, `handleCenter`, `handleFocusInvalid`, `drillIntoContainer`, `handleJumpToContainer`, `handleFocusSearchResult`, `lastExternalFocusNonceRef` focus effect, and responsive/overlay effects.
4. `useTopologyPointerDrag` runs after step 3, receiving `handleMoveGhostNode` and mutation callbacks.
5. `frontend/src/components/map/view/useTopologyPreviewsAndPersistence.ts`: Runs last, receiving `handleJumpToContainer`, mutation callbacks, and `handleUndo`; owns auto-layout & reconciliation preview handlers, empty-canvas/portal link suggestion handlers, `runMapPersist` / `handleSaveClick` / `handleSaveAndCloseClick` / `handleCloseClick` (`pendingSaveSelectionRef`), and global keyboard shortcuts (`Delete`, Undo, Escape respecting the exact dual two-argument `isEditableKeyboardTarget(e.target, topologyRootRef.current) || isEditableKeyboardTarget(document.activeElement, topologyRootRef.current)` check, `hasBlockingOverlayOpen`, and `!e.repeat`, keeping single-snapshot Undo-backed deletions with `statusNotice`).
- `frontend/src/components/map/view/TopologyDialogsHost.tsx`: Renders `MapContextMenu`, `PassageHubCollisionModal`, `EmptyCanvasCreateModal`, `GroupIntoContainerModal`, `StandaloneContainerCreateModal`, `PortalPromotionModal`, and `MapIconBrowserModal`.
- `frontend/src/components/map/view/TopologyDetailsRegion.tsx`: Desktop right `MapDetailsDrawer` / placeholder + mobile docked peek bar (`map-mobile-peek-bar`) + mobile expandable bottom sheet (`map-mobile-sheet-backdrop` / `map-mobile-details-sheet`).
- `frontend/src/components/SpatialTopologyView.tsx` (`<= 680 LOC`): Preserves every existing export (`SelectedEdgeState`, `COMPASS_ANGLES`, `COMPASS_ORDER`, `CONTAINER_DEPTH_LABELS`, `OPPOSITE_COMPASS`, `buildContainerBreadcrumbChain`, `computeDynamicPortalIds`, `computeFullMapCoords`, `computeGhostNodeCoords`, `computePromotionCandidates`, `computeScopedAutoLayout`, `computeViewportFitForCoords`, `inferCompassDirection`, `pickCompassSlot`, `projectTopologyForDepth`, `resolveInitialMapFocus`, all 9 projected/promotion types, `SpatialTopologyViewProps`, `SpatialTopologyView`), wires steps 1–5 in order, and renders `TopologyHeaderToolbar`, `MapConsistencyPanel`, `MapPaletteBar`, `SpatialTopologyCanvas`, `TopologyDialogsHost`, and `TopologyDetailsRegion`.

### FR-7: Unit Tests, Baseline Ratchet & Architecture Docs
1. Add `frontend/src/components/map/__tests__/mapTopologyDecomposition.test.tsx` testing pure helpers (`topologySnapshotOps`, `mutations/edgeSnapshotOps`, `consistency/*` facade parity, and `buildRenderedEdgeModels`), plus `ReactDOMServer.renderToStaticMarkup` parity across `SpatialTopologyCanvas` (asserting SVG/HTML paint DOM index order `edge-lines` < `edge-badges` < `nodes` < `edge-quick-delete` < `</svg>` < `inline-edge-editor` alongside editor-only quick-delete gating and `· N` suppression), `MapDetailsDrawer` (Level 0/1/2+ `MagicWandButton` scoping), `MapDialogs`, and `SpatialTopologyView`.
2. Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all 6 target files are completely removed from `scripts/code_budget_baseline.json`, with `--check` and `--strict-ratchet` reporting `0` violations and untouched grandfathered files (`topologyProjection.ts`, `MapLinkInspectorSection.tsx`, `MapPropsSection.tsx`, `WorldInspectorModal.tsx`) remaining unaltered.
3. Regenerate `docs/architecture/` via `backend/.venv/bin/python scripts/generate_arch_docs.py` and verify `--check`, `npm --prefix frontend run mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, and backend `ruff`/`tach`/`pytest`.

---

## 4. Acceptance Criteria

1. `SpatialTopologyView.tsx` (`<= 680 LOC`), `SpatialTopologyCanvas.tsx` (`<= 450 LOC`), `MapDetailsDrawer.tsx` (`<= 350 LOC`), `useTopologyMutations.ts` (`<= 300 LOC`), `MapDialogs.tsx` (`<= 80 LOC`), `spatialConsistency.ts` (`<= 80 LOC`), and every new `.ts`/`.tsx` file are strictly `<= 800 LOC`.
2. `scripts/code_budget_baseline.json` contains zero entries for all 6 target files or any newly created file, and `scripts/check_code_budgets.py --strict-ratchet` passes with 0 violations.
3. Every existing public export from all 6 original files (including `WorldPromptContext` on `MapDetailsDrawer.tsx` and all 16 re-exports on `SpatialTopologyView.tsx`) resolves identically, and all untouched grandfathered files remain unedited.
4. Full verification suite passes inside `.worktrees/map-topology-editor-decomposition`:
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - Backend `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests` pass with zero regressions.
