---
feature: map-topology-editor-decomposition
epic: codebase-modularization-and-budgets
github_issue: 9
target_version: 0.78.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Map Topology Editor Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#9](https://github.com/diegolima/CyberCantina/issues/9)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/map-topology-editor-decomposition` (`feat/map-topology-editor-decomposition`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `frontend/src/components/map/spatialConsistency.ts` (`2,421 LOC` -> `<= 80 LOC` facade)
- [x] Create strict acyclic 5-module DAG in `frontend/src/components/map/consistency/` (`<= 800 LOC` per file, targeting `<= 650 LOC`):
  1. `typesAndAnchors.ts`: `COMPASS_UNIT_VECTORS`, solver constants, exported interfaces/types, compass/distance normalization helpers, `isValidSpatialAnchor`, `getValidAnchorCandidates`, `getContainerAncestors`, `findLowestCommonContainer`, tolerance helpers
  2. `scopeReduction.ts`: `ReducedPair`, `VirtualPortalOffset`, `ScopedSolverContext`, `solveSpdCholesky`, `getVisibleEdges`, `getSecretHiddenAnchorLocationIds`, `resolveChildContainerMap`, `buildReducedPairsForScope` (excludes `computeChildPortalOffsets`)
  3. `basisAndReconciler.ts`: `solveReconciliationInternal` (leaf Cholesky solver) + `solvePriorityBasisPositions`
  4. `scopeLayoutSolver.ts`: self-contained mutual-recursion group (`computeChildPortalOffsets`, `countChildBoundaryIssues`, `solveSingleScopePass`, `solveScopeLayoutInternal`)
  5. `diagnosticsAndGeometry.ts`: `estimateImpliedEdgeDistance`, `suggestExistingLinkGeometry`, `analyzeSpatialConsistency`, `computeReconciliationPlan`, `analyzeWorldConsistencySummary`
- [x] Slim `frontend/src/components/map/spatialConsistency.ts` (`<= 80 LOC`) into a pure re-export facade preserving all existing exports
- [x] Verify Stage 1:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/map/__tests__/spatialConsistency.test.ts src/components/map/__tests__/spatialConsistencyUi.test.tsx`

## Stage 2: Decompose `frontend/src/components/map/useTopologyMutations.ts` (`2,262 LOC` -> `<= 300 LOC` coordinator)
- [x] Create pure edge snapshot helper module `frontend/src/components/map/mutations/edgeSnapshotOps.ts` (~350 LOC):
  - `EdgePairPatch`, `applyAdjustmentsToEdges`, `reassignEdgeCompassSlot`, `normalizeObstacleList`, `normalizeTravelModeInput`, `resolveNodeConnectionEndpoint`, `buildBidirectionalEdgePair`, `resolveDefaultNewEdgeDistance`, `applyEdgePairPatchToEdges`, `canDeleteEdgePure`
- [x] Create `frontend/src/components/map/topologySnapshotOps.ts` (~420 LOC):
  - Re-exports every public `edgeSnapshotOps.ts` symbol plus `sanitizeSnapshotAnchors`, node/container snapshot transforms (`computeHubCollisionSnapshot`, `computeLocationToContainerSnapshot`, `computeGroupIntoContainerSnapshot`, `computeMoveOutSnapshot`), and pure guard evaluators (`canDeleteLocation`, `canDeleteContainer`, `canConvertLocation`, `canMoveOutToParent`)
- [x] Create focused sub-hooks in `frontend/src/components/map/mutations/` (`<= 800 LOC` per file):
  - `useTopologyConnectionMutations.ts`: direct edge creation, `initiateConnection`, portal prompt confirm, hub collision confirm, empty-canvas create/link-existing
  - `useTopologyEntityMutations.ts`: location/container patching, reset coordinates, standalone container creation, group/move-out, convert-to-container, delete & set-starting-location handlers + `can*` guards
  - `useTopologyEdgeMutations.ts`: edge pair patch, distance/blocked/secret/label/slot updates, reconciliation adjustments, `canDeleteEdge` / `deleteEdgeIds` / single & group edge deletion
- [x] Slim `frontend/src/components/map/useTopologyMutations.ts` (`<= 300 LOC`) re-exporting all pure snapshot exports + `UseTopologyMutationsParams` + `useTopologyMutations` and owning `commitGraphWithConsistencyAutoSync`
- [x] Verify Stage 2:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/mapEditor.test.tsx src/components/__tests__/firstClassMapLinks.test.tsx src/components/__tests__/locationContainers.test.tsx src/components/map/__tests__/spatialConsistency.test.ts src/components/map/__tests__/spatialConsistencyUi.test.tsx`

## Stage 3: Decompose `frontend/src/components/map/MapDialogs.tsx` (`2,374 LOC` -> `<= 80 LOC` barrel)
- [x] Create `frontend/src/components/map/dialogs/` (`<= 800 LOC` per file, targeting `<= 650 LOC`):
  - `PassageHubCollisionModal.tsx`
  - `EmptyCanvasLinkExistingSection.tsx` (existing target filter/selection list + source/target compass port pickers)
  - `EmptyCanvasCreateModal.tsx`
  - `GroupIntoContainerModal.tsx`
  - `StandaloneContainerCreateModal.tsx`
  - `MapContextMenu.tsx`
  - `MapIconBrowserModal.tsx`
- [x] Slim `frontend/src/components/map/MapDialogs.tsx` (`<= 80 LOC`) into a barrel re-exporting every state type, props interface, and component (`useTopologyPointerDrag.ts` untouched)
- [x] Verify Stage 3:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/mapEditor.test.tsx src/components/map/__tests__/spatialConsistencyUi.test.tsx`

## Stage 4: Decompose `frontend/src/components/map/MapDetailsDrawer.tsx` (`2,879 LOC` -> `<= 350 LOC` coordinator)
- [x] Create `frontend/src/components/map/drawer/` (`<= 800 LOC` per file, targeting `<= 650 LOC`):
  - `MapIconPickerPopover.tsx`
  - `MapEntityImageSection.tsx`
  - `GhostPortalInspector.tsx`
  - `ContainerInspectorForm.tsx` (strictly keeping `MagicWandButton` scoped to `depth === 1`, omitted on Levels 2–4, calling `onOpenLightbox`)
  - `LocationInspectorFooterSections.tsx` (`L2567–2879`: external cross-boundary note, `MapPropsSection`, `MapLoreSection`, GM routes, present characters/media, touch actions)
  - `LocationInspectorForm.tsx` (`L1960–2566`: owns `nameDraft` + `selectedLocation?.name` sync `useEffect`, preserves anchor picker, role toggles, prose/tags/wand controls, `onOpenLightbox`, delegating footer)
- [x] Slim `frontend/src/components/map/MapDetailsDrawer.tsx` (`<= 350 LOC`) preserving all exports (`ContainerSupernodeStats`, `ExternalPortalEntry`, `MapDetailsDrawerProps`, `WorldPromptContext` type re-export, `MapDetailsDrawer`), `useMagicWand`, `selectedLocIdRef` / `selectedContIdRef` / `selectedContDepthRef` staleness guards, and a single lifted `<ImageLightboxModal>` mount (`lightboxImage` state + `onOpenLightbox`); leave `MapLinkInspectorSection.tsx` & `MapPropsSection.tsx` untouched
- [x] Verify Stage 4:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/mapEditor.test.tsx src/components/__tests__/firstClassMapLinks.test.tsx src/components/__tests__/locationContainers.test.tsx src/components/__tests__/trackedLocationProps.test.tsx src/components/__tests__/uxAndWandPolish.test.tsx src/components/__tests__/worldMedia.test.tsx src/components/__tests__/startingLocationsAndPartiesUi.test.tsx src/components/__tests__/clockRoutinesUi.test.tsx src/components/__tests__/campaignLoreGmAndMajorEvents.test.tsx src/components/map/__tests__/spatialConsistencyUi.test.tsx`

## Stage 5: Decompose `frontend/src/components/map/SpatialTopologyCanvas.tsx` (`3,562 LOC` -> `<= 450 LOC` coordinator)
- [x] Create `frontend/src/components/map/canvas/` (`<= 800 LOC` per file, targeting `<= 650 LOC`):
  - `canvasTypes.ts`: canvas render/gesture types + pure `buildRenderedEdgeModels` view-model builder
  - `useCanvasPointerGestures.ts`: wheel/pinch/pan/tap-vs-drag gestures, `edgeHoverTimeoutRef` hover bridge, inline edge editor commit/step handlers, `toggleBadgeTimePreview`
  - `CanvasEdgesLayer.tsx`: exports `CanvasEdgesLayer` (Layers 1 & 2: `<g data-layer="edge-lines">` edge lines/hit-targets/guide lines + `<g data-layer="edge-badges">` distance badges hiding `· N` when `groupedCount <= 1`) AND `CanvasEdgeQuickDeleteLayer` (Layer 4: `<g data-layer="edge-quick-delete">` editor-only hover quick-delete `"X"` control on badge corner, no full-line red recoloring)
  - `CanvasLocationNodes.tsx`: Level 0 location/hub shapes, status/anchor/portal/start badges, unreachable dots, reciprocal port highlights, and 8 compass ports
  - `CanvasNodesLayer.tsx`: Layer 3 (`<g data-layer="nodes">`) container supernodes, `<CanvasLocationNodes />`, and shared external ghost nodes
  - `CanvasMovementOverlay.tsx`: GM-mode movement route lines and mid-edge transit pins
  - `CanvasHtmlOverlays.tsx`: screen-space HTML inline distance editor (`<div data-layer="inline-edge-editor">`, never `<foreignObject>`, `.select()` on mount, `stopPropagation()`, stepper `e.preventDefault()`), mobile banners, preview bars, feedback pill, legend/FAB, center & zoom pill
- [x] Slim `frontend/src/components/map/SpatialTopologyCanvas.tsx` (`<= 450 LOC`) preserving `SpatialTopologyCanvasProps`, `SpatialTopologyCanvas`, and exact SVG layer + HTML overlay order: `<CanvasEdgesLayer />` -> `<CanvasNodesLayer />` -> `<CanvasEdgeQuickDeleteLayer />` -> `<CanvasMovementOverlay />` -> `</svg>` -> `<CanvasHtmlOverlays />`
- [x] Verify Stage 5:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/mapEditor.test.tsx src/components/__tests__/firstClassMapLinks.test.tsx src/components/__tests__/mapAutoLayout.test.tsx src/components/__tests__/offscreenMovementUi.test.tsx src/components/__tests__/startingLocationsAndPartiesUi.test.tsx src/components/__tests__/mapMobileGestures.test.tsx`

## Stage 6: Decompose `frontend/src/components/SpatialTopologyView.tsx` (`2,751 LOC` -> `<= 680 LOC` orchestrator)
- [x] Create `frontend/src/components/map/view/` (`<= 800 LOC` per file, targeting `<= 650 LOC`):
  - `index.ts`: view module barrel
  - `useTopologyViewProjections.ts`: Step 1 projections, reachability/container validation, spatial consistency reports, layout coordinates/ghost coordinates, and preview/snapshot types
  - `useTopologyViewportAndFocus.ts`: initialized AFTER `useTopologyMutations` (receives `patchContainer` for `handleMoveGhostNode`/`handleResetGhostCoords`); pan/zoom state & refs, `handleCenter`, `handleFocusInvalid`, container drill/jump (`handleJumpToContainer`), search focus, external focus nonce effect, overlay/resize/reconciliation effects
  - `useTopologyPreviewsAndPersistence.ts`: initialized AFTER `useTopologyViewportAndFocus` & `useTopologyPointerDrag` (receives `handleJumpToContainer`, mutation callbacks, and `handleUndo`); auto-layout & reconcile preview handlers, save/save-and-close/close flow (`pendingSaveSelectionRef`), and global `Delete`/Undo/`Escape` keyboard shortcuts enforcing the dual two-argument `isEditableKeyboardTarget(e.target, topologyRootRef.current) || isEditableKeyboardTarget(document.activeElement, topologyRootRef.current)` check, `hasBlockingOverlayOpen`, `!e.repeat`, and single-snapshot Undo
  - `TopologyDialogsHost.tsx`: hosts `MapContextMenu`, `PassageHubCollisionModal`, `EmptyCanvasCreateModal`, `GroupIntoContainerModal`, `StandaloneContainerCreateModal`, `PortalPromotionModal`, and `MapIconBrowserModal` (including empty-canvas/portal suggestion memos & callbacks)
  - `TopologyDetailsRegion.tsx`: desktop right drawer / placeholder + mobile docked peek bar & bottom sheet
- [x] Slim `frontend/src/components/SpatialTopologyView.tsx` (`<= 680 LOC`) wiring the 5-step acyclic initialization sequence (`state/projections` -> `useTopologyMutations` -> `useTopologyViewportAndFocus` -> `useTopologyPointerDrag` -> `useTopologyPreviewsAndPersistence`), preserving every re-export (`SelectedEdgeState`, 15 `topologyProjection` constants/functions + 9 types, `SpatialTopologyViewProps`, `SpatialTopologyView`), and leaving `topologyProjection.ts` and `WorldInspectorModal.tsx` untouched
- [x] Verify Stage 6:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 7: Decomposition Tests, Baseline Ratchet, Architecture Docs & Full Verification
- [x] Add `frontend/src/components/map/__tests__/mapTopologyDecomposition.test.tsx`:
  - Direct unit tests for `topologySnapshotOps`, `mutations/edgeSnapshotOps`, `consistency/*` facade parity, and `buildRenderedEdgeModels` (including `groupedCount <= 1` suffix omission and editor-only quick-delete flags)
  - `ReactDOMServer.renderToStaticMarkup` parity checks across `SpatialTopologyCanvas` (asserting exact DOM order: `data-layer="edge-lines"` < `data-layer="edge-badges"` < `data-layer="nodes"` < `data-layer="edge-quick-delete"` < `</g></svg>` < `data-layer="inline-edge-editor"`), `MapDetailsDrawer` (Level 0/1/2+ `MagicWandButton` scoping), `MapDialogs`, and `SpatialTopologyView`
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all 6 target files are completely removed from `scripts/code_budget_baseline.json` (and untouched grandfathered files remain unchanged)
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/map-topology-editor-decomposition`:
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal frontend structural modularization with zero user-facing UI, mechanic, command, or workflow changes.
