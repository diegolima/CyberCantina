---
feature: map-topology-editor-decomposition
epic: codebase-modularization-and-budgets
github_issue: 9
target_version: 0.78.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — Map Topology Editor Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#9](https://github.com/diegolima/CyberCantina/issues/9)

---

## Traps, Edge Cases & Planned Mitigations

### 1. SVG Canvas Inline Editor, Hover Bridge & Paint Order Contracts (`AGENTS.md` + Global Guardrails)
- **Trap:** Mounting the inline link distance `<input>` inside SVG `<foreignObject>` under zoomed/panned `<g transform>` causes browser repaint glitches and bubbles pointer events into `<svg>` pan-release dismissal. Separately, a single sibling `<CanvasEdgesLayer />` cannot satisfy `SpatialTopologyCanvas.tsx`'s exact SVG DOM order because Layer 3 (`<g data-layer="nodes">`, `L1720`) sits **between** Layer 1–2 (`<g data-layer="edge-lines">` `L1290` + `<g data-layer="edge-badges">` `L1486`) and Layer 4 (`<g data-layer="edge-quick-delete">` `L2753`). Altering hover classes or badge labels can also reintroduce full-line red recoloring or unwanted `· 1` bundle suffixes (`groupedCount <= 1`), or expose editor quick-delete `"X"` in campaign mode / locked turns.
- **Mitigation:**
  - Keep `CanvasHtmlOverlays.tsx` mounted as a screen-space HTML sibling overlay inside `.map-canvas-wrap` outside `<svg>`, preserving `.select()` on mount, `stopPropagation()` on pointer events, and `e.preventDefault()` on stepper `onMouseDown`.
  - Export TWO focused components from `canvas/CanvasEdgesLayer.tsx`: `CanvasEdgesLayer` (Layers 1 & 2: `<g data-layer="edge-lines">` and `<g data-layer="edge-badges">`, omitting `· N` when `groupedCount <= 1`, mounted **before** `<CanvasNodesLayer />`) and `CanvasEdgeQuickDeleteLayer` (Layer 4: `<g data-layer="edge-quick-delete">`, rendered strictly when `mode === "editor" && !isMutatingLocked` on the top-right badge corner with an invisible hover bridge and no full-line red recoloring, mounted **after** `<CanvasNodesLayer />` and **before** `<CanvasMovementOverlay />`).
  - Cover badge suffix suppression, editor-only quick-delete gating, and exact SVG/HTML layer DOM paint order (`edge-lines` < `edge-badges` < `nodes` < `edge-quick-delete` < `</svg>` < `inline-edge-editor`) in `mapTopologyDecomposition.test.tsx`.

### 2. Global Keyboard Shortcuts & Single-Snapshot Undo-Backed Deletions
- **Trap:** Moving `SpatialTopologyView.tsx`'s `keydown` handler (`L1770–1882`: `Delete`, `Ctrl/Cmd+Z` Undo, `Escape`) into `useTopologyPreviewsAndPersistence.ts` risks breaking its dual two-argument `isEditableKeyboardTarget` check or `hasBlockingOverlayOpen` / `!e.repeat` guards (firing canvas `Delete` while typing inside inputs, textareas, selects, contenteditables, or dialogs), or accidentally adding confirmation prompts to single-snapshot deletions.
- **Mitigation:**
  - Preserve the exact dual two-argument check (`isEditableKeyboardTarget(e.target, topologyRootRef.current) || isEditableKeyboardTarget(typeof document !== "undefined" ? document.activeElement : null, topologyRootRef.current)`) together with `hasBlockingOverlayOpen` and `!e.repeat` guards inside `useTopologyPreviewsAndPersistence.ts`.
  - Keep `Delete` key and badge `"X"` deletions single-snapshot Undo-backed without extra confirmation modals, while surfacing `canDeleteLocation` / `canDeleteContainer` / `canDeleteEdge` block reasons via `statusNotice`.

### 3. Mutual Recursion in `spatialConsistency.ts` & Hidden Oversize Splits Across the 6 Targets
- **Trap:** In `spatialConsistency.ts`, the scoped solver contains an active mutual recursion cycle (`computeChildPortalOffsets` [`L786`] -> `solveScopeLayoutInternal` [`L1494`] -> `solveSingleScopePass` [`L1139`] -> `computeChildPortalOffsets` + `solveScopeLayoutInternal`, and `solvePriorityBasisPositions` [`L851`] -> `solveReconciliationInternal` [`L1623`]). Splitting those across separate files (e.g., `scopeReduction.ts` + `basisAndPassSolver.ts` + `recursiveReconciler.ts`) creates a 3-way circular dependency flagged by `depcruise` (`no-circular`). In addition, several inner sections would exceed `800 LOC` if extracted as single files (`EmptyCanvasCreateModal` `766 LOC`, `LocationInspectorForm` `920 LOC`, `CanvasNodesLayer` `1,031 LOC`, `topologySnapshotOps` pure transforms `~800 LOC`).
- **Mitigation:**
  - Keep `spatialConsistency.ts` decomposition strictly acyclic via 5 bottom-up DAG modules: `typesAndAnchors.ts` -> `scopeReduction.ts` (without `computeChildPortalOffsets`) -> `basisAndReconciler.ts` (`solveReconciliationInternal` + `solvePriorityBasisPositions`) -> `scopeLayoutSolver.ts` (self-containing `computeChildPortalOffsets`, `countChildBoundaryIssues`, `solveSingleScopePass`, `solveScopeLayoutInternal`) -> `diagnosticsAndGeometry.ts`.
  - Split `EmptyCanvasCreateModal` with `dialogs/EmptyCanvasLinkExistingSection.tsx`.
  - Split `LocationInspectorForm` at `L2567` with `drawer/LocationInspectorFooterSections.tsx`.
  - Split `CanvasNodesLayer` with `canvas/CanvasLocationNodes.tsx`.
  - Split pure mutation logic cleanly across `mutations/edgeSnapshotOps.ts` (~350 LOC) and `topologySnapshotOps.ts` (~420 LOC) plus 3 focused sub-hooks (`useTopologyConnectionMutations`, `useTopologyEntityMutations`, `useTopologyEdgeMutations`), targeting `<= 650 LOC` per new file.

### 4. Compatibility Facades, Test Import Paths, Lightbox & Untouched Grandfathered Files
- **Trap:** 15 Vitest test suites plus `LiveInspector.tsx`, `WorldInspectorModal.tsx`, `worldDraftMappers.ts`, `MapConsistencyPanel.tsx`, `PortalPromotionModal.tsx`, `MapLinkInspectorSection.tsx`, and `useTopologyPointerDrag.ts` import symbols directly from `SpatialTopologyView.tsx` (16 re-exported `topologyProjection` symbols + props/component), `SpatialTopologyCanvas.tsx`, `MapDetailsDrawer.tsx` (including `export type { WorldPromptContext };` on `L86`), `MapDialogs.tsx`, `useTopologyMutations.ts`, and `spatialConsistency.ts`. Furthermore, `MapDetailsDrawer.tsx` (`L1073`, `L1946`, `L2867`) owns a single `lightboxImage` state whose `<ImageLightboxModal>` JSX was duplicated in both Container and Location return branches. Touching grandfathered files (`topologyProjection.ts`, `MapLinkInspectorSection.tsx`, `MapPropsSection.tsx`, `WorldInspectorModal.tsx`) would trigger baseline violations.
- **Mitigation:**
  - Keep all 6 original files at their exact paths with 100% preserved public named/type exports (explicitly including `export type { WorldPromptContext };` on `MapDetailsDrawer.tsx` and all 16 re-exports on `SpatialTopologyView.tsx`).
  - Lift the single `<ImageLightboxModal>` mount (`lightboxImage` state + `onOpenLightbox` callback) into `MapDetailsDrawer.tsx`, removing the duplicate modal JSX across `ContainerInspectorForm` and `LocationInspectorForm`.
  - Leave `topologyProjection.ts`, `MapLinkInspectorSection.tsx`, `MapPropsSection.tsx`, `WorldInspectorModal.tsx`, and `mapIcons.ts` completely untouched.

### 5. `MagicWandButton` Depth Scoping, `nameDraft` Ownership & Selection Staleness Guards in `MapDetailsDrawer`
- **Trap:** Splitting `ContainerInspectorForm.tsx` and `LocationInspectorForm.tsx` from `MapDetailsDrawer.tsx` could expose `MagicWandButton` on Levels 2–4 Containers (violating `AGENTS.md`: strictly Level 0 Locations and Level 1 `depth === 1` Containers), drop `selectedLocIdRef` / `selectedContIdRef` / `selectedContDepthRef` async staleness checks, or break `nameDraft` synchronization (`L1086–1090`) with `selectedLocation?.name`.
- **Mitigation:**
  - Keep `useMagicWand`, `selectedLocIdRef`, `selectedContIdRef`, `selectedContDepthRef`, and their sync `useEffect` inside `MapDetailsDrawer.tsx`, passing validated callbacks to `ContainerInspectorForm` and `LocationInspectorForm`.
  - Move `nameDraft` + its `selectedLocation?.name` sync `useEffect` into `LocationInspectorForm.tsx`.
  - Preserve `container.depth === 1` gating on `ContainerInspectorForm` (omitting `MagicWandButton` on `depth !== 1`) and verify via SSR tests.

### 6. `dependency-cruiser` Acyclic Rules & `css:audit` (0 Orphan Classes)
- **Trap:** Placing any new map hook under `frontend/src/hooks/` that imports from `components/map/*` violates `no-hooks-to-components`, cross-importing between sibling `canvas/`/`drawer/`/`mutations/`/`view/` modules (or splitting mutually recursive solver functions across `consistency/*` modules) violates `no-circular`, and JSX typos during extraction cause `css:audit` orphan-class failures.
- **Mitigation:**
  - Keep all extracted hooks inside `frontend/src/components/map/{canvas,mutations,view}/` (never `src/hooks/`).
  - Keep pure type/view-model modules (`consistency/typesAndAnchors.ts`, `mutations/edgeSnapshotOps.ts`, `topologySnapshotOps.ts`, `canvas/canvasTypes.ts`) strictly bottom-of-DAG with zero UI component imports, and enforce the acyclic 5-module `consistency/` DAG (`typesAndAnchors` -> `scopeReduction` -> `basisAndReconciler` -> `scopeLayoutSolver` -> `diagnosticsAndGeometry`).
  - Run `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit` after every stage.

### 7. Synchronous Ref Mirrors & Cross-Hook Coordination
- **Trap:** `SpatialTopologyCanvas` relies on synchronous ref mirrors (`zoomRef`, `panRef`, `viewBoxRef`, `panPointerIdRef`, `panPointerTypeRef`, `pendingTapTargetRef`, `activeTouchPointersRef`, `pinchStateRef`, `lastEmptyTapRef`, `edgeHoverTimeoutRef`) shared between SVG pointer handlers, wheel/pinch listeners, and `SpatialTopologyView` (`centerNonceRef`, `lastExternalFocusNonceRef`, `pendingSaveSelectionRef`). Breaking ref timing causes pan jumps, lost pinch anchors, or stale save selection restoration.
- **Mitigation:**
  - Allocate gesture refs inside `SpatialTopologyCanvas` or `useCanvasPointerGestures` with explicit synchronized updates (`zoomRef.current = zoom`, etc.) before delegating callbacks to `CanvasEdgesLayer`, `CanvasNodesLayer`, and `CanvasHtmlOverlays`, and keep `useTopologyPointerDrag.ts` integration in `SpatialTopologyView.tsx` completely unchanged.

### 8. Acyclic Hook Initialization Order Inside `SpatialTopologyView.tsx`
- **Trap:** Naive hook extraction inside `SpatialTopologyView.tsx` creates circular hook dependencies because `useTopologyViewportAndFocus` (`handleMoveGhostNode`, `handleResetGhostCoords`) requires `patchContainer` returned by `useTopologyMutations`, `useTopologyPointerDrag` requires `handleMoveGhostNode` plus mutation callbacks, and `useTopologyPreviewsAndPersistence` (`handleJumpToDiagnostic`) requires `handleJumpToContainer` returned by `useTopologyViewportAndFocus`.
- **Mitigation:**
  - Enforce this exact 5-step initialization sequence inside `SpatialTopologyView.tsx`:
    1. Core graph state (`draft`, `undoStack`) and derived projections (`projectedTopology`, `consistencyReport`, `fullMapCoords`, `visibleFootprints`, `ghostCoords`, `occupiedSlotsByLocId`)
    2. `useTopologyMutations` (provides `patchContainer` and all mutation handlers)
    3. `useTopologyViewportAndFocus` (receives `patchContainer`, exposes `handleJumpToContainer`, `drillIntoContainer`, `handleCenter`, `handleFocusInvalid`, `handleFocusSearchResult`, `handleMoveGhostNode`, `handleResetGhostCoords`)
    4. `useTopologyPointerDrag` (receives `handleMoveGhostNode` and mutation callbacks)
    5. `useTopologyPreviewsAndPersistence` (receives `handleJumpToContainer`, mutation callbacks, and `handleUndo`).
