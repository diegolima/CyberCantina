import type React from "react";
import { useCallback, useEffect } from "react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import type {
  EmptyCanvasLinkState,
  GroupIntoContainerState,
  MapContextMenuState,
  PassageHubCollisionState,
  StandaloneContainerCreateState,
} from "../MapDialogs";
import type { PaletteItemKind } from "../MapPaletteBar";
import {
  computeScopedAutoLayout,
  computeViewportFitForCoords,
} from "../mapAutoLayout";
import {
  computeResponsiveViewBox,
  isEditableKeyboardTarget,
} from "../mapGeometry";
import type {
  ConsistencyReport,
  EdgeConsistencyDiagnostic,
  ReconciliationAdjustment,
} from "../spatialConsistency";
import {
  cloneGraph,
  resolveBundleLinkPairs,
  type GraphSnapshot,
  type LinkDragState,
  type NodeDragState,
  type PortReassignDragState,
  type ProjectedDepthTopology,
  type PromotionPromptState,
  type SelectedEdgeState,
} from "../topologyProjection";
import type { EdgePairPatch } from "../topologySnapshotOps";
import type {
  AutoLayoutPreviewState,
  PendingSaveSelectionSnapshot,
  ReconcilePreviewState,
} from "./useTopologyViewProjections";

export interface UseTopologyPreviewsAndPersistenceParams {
  isControlledExternally: boolean;
  effectiveDirty: boolean;
  effectiveSaving: boolean;
  effectiveMutatingLocked: boolean;
  isMutatingLocked: boolean;
  hasBlockingErrors: boolean;
  canAutoLayout: boolean;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  currentContainerId: string | null;
  containerMap: Map<string, LocationContainer>;
  locationMap: Map<string, LocationNode>;
  projectedTopology: ProjectedDepthTopology;
  visibleFootprints: Record<string, { halfW: number; halfH: number }>;
  consistencyReport: ConsistencyReport;
  emptyCanvasModal: EmptyCanvasLinkState | null;
  contextMenu: MapContextMenuState | null;
  setContextMenu: React.Dispatch<React.SetStateAction<MapContextMenuState | null>>;
  hubCollisionModal: PassageHubCollisionState | null;
  groupModal: GroupIntoContainerState | null;
  standaloneContainerModal: StandaloneContainerCreateState | null;
  promotionPrompt: PromotionPromptState | null;
  iconBrowserTarget: { targetKind: "location" | "container"; targetId: string } | null;
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  autoLayoutPreview: AutoLayoutPreviewState | null;
  setAutoLayoutPreview: React.Dispatch<
    React.SetStateAction<AutoLayoutPreviewState | null>
  >;
  reconcilePreview: ReconcilePreviewState | null;
  setReconcilePreview: React.Dispatch<
    React.SetStateAction<ReconcilePreviewState | null>
  >;
  isConsistencyPanelOpen: boolean;
  setIsConsistencyPanelOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  setInternalSaving: React.Dispatch<React.SetStateAction<boolean>>;
  setSaveError: React.Dispatch<React.SetStateAction<string | null>>;
  setInternalDirty: React.Dispatch<React.SetStateAction<boolean>>;
  undoStackLength: number;
  setUndoStack: React.Dispatch<React.SetStateAction<GraphSnapshot[]>>;
  setNodeDrag: React.Dispatch<React.SetStateAction<NodeDragState | null>>;
  setLinkDrag: React.Dispatch<React.SetStateAction<LinkDragState | null>>;
  setPortReassignDrag: React.Dispatch<
    React.SetStateAction<PortReassignDragState | null>
  >;
  selectedEdgeState: SelectedEdgeState | null;
  setSelectedEdgeState: React.Dispatch<React.SetStateAction<SelectedEdgeState | null>>;
  selectedGhostLocId: string | null;
  setSelectedGhostLocId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedContainerId: string | null;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedLocId: string | null;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  isMobileViewport: boolean;
  pan: { x: number; y: number };
  setPan: React.Dispatch<React.SetStateAction<{ x: number; y: number }>>;
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
  topologyRootRef: React.RefObject<HTMLDivElement | null>;
  canvasWrapRef: React.RefObject<HTMLDivElement | null>;
  pendingSaveSelectionRef: React.MutableRefObject<PendingSaveSelectionSnapshot | null>;
  commitNextGraph: (next: GraphSnapshot, pushUndo?: boolean) => void;
  handleUndo: () => void;
  handleJumpToContainer: (targetContainerId: string | null, focusLocId?: string) => void;
  selectEdgePair: (edgeId: string, returnBundleEdgeIds?: string[]) => void;
  selectEdgeBundle: (edgeIds: string[]) => void;
  createStandaloneAt: (kind: PaletteItemKind, x: number, y: number) => void;
  executeImmediateContainerMove: (
    draggedKind: "location" | "container",
    draggedId: string,
    targetContainerId: string | null
  ) => void;
  applyReconciliationAdjustments: (
    adjustments: readonly ReconciliationAdjustment[]
  ) => number | void;
  handlePatchEdgePair: (edgeId: string, patch: EdgePairPatch) => void;
  canDeleteEdge: (edgeId: string) => { allowed: boolean; reason?: string };
  canDeleteContainer: (contId: string) => { allowed: boolean; reason?: string };
  canDeleteLocation: (locId: string) => { allowed: boolean; reason?: string };
  handleDeleteEdge: (edgeId: string) => void;
  handleDeleteContainer: (contId: string) => void;
  handleDeleteLocation: (locId: string) => void;
  hasDetailsOpen: boolean;
  setIsMobileSheetExpanded: React.Dispatch<React.SetStateAction<boolean>>;
  onSaveMap?: (graph: GraphSnapshot) => Promise<boolean | void> | boolean | void;
  onSaveAndCloseMap?: (
    graph: GraphSnapshot
  ) => Promise<boolean | void> | boolean | void;
  onClose?: () => void;
  onRequestClose?: () => void;
}

export function useTopologyPreviewsAndPersistence({
  isControlledExternally,
  effectiveDirty,
  effectiveSaving,
  effectiveMutatingLocked,
  isMutatingLocked,
  hasBlockingErrors,
  canAutoLayout,
  workingContainers,
  workingLocations,
  workingEdges,
  currentContainerId,
  containerMap,
  locationMap,
  projectedTopology,
  visibleFootprints,
  consistencyReport,
  emptyCanvasModal,
  contextMenu,
  setContextMenu,
  hubCollisionModal,
  groupModal,
  standaloneContainerModal,
  promotionPrompt,
  iconBrowserTarget,
  inlineEdgeEdit,
  setInlineEdgeEdit,
  autoLayoutPreview,
  setAutoLayoutPreview,
  reconcilePreview,
  setReconcilePreview,
  isConsistencyPanelOpen,
  setIsConsistencyPanelOpen,
  setStatusNotice,
  setInternalSaving,
  setSaveError,
  setInternalDirty,
  undoStackLength,
  setUndoStack,
  setNodeDrag,
  setLinkDrag,
  setPortReassignDrag,
  selectedEdgeState,
  setSelectedEdgeState,
  selectedGhostLocId,
  setSelectedGhostLocId,
  selectedContainerId,
  setSelectedContainerId,
  selectedLocId,
  setSelectedLocId,
  isMobileViewport,
  pan,
  setPan,
  zoom,
  setZoom,
  topologyRootRef,
  canvasWrapRef,
  pendingSaveSelectionRef,
  commitNextGraph,
  handleUndo,
  handleJumpToContainer,
  selectEdgePair,
  selectEdgeBundle,
  createStandaloneAt,
  executeImmediateContainerMove,
  applyReconciliationAdjustments,
  handlePatchEdgePair,
  canDeleteEdge,
  canDeleteContainer,
  canDeleteLocation,
  handleDeleteEdge,
  handleDeleteContainer,
  handleDeleteLocation,
  hasDetailsOpen,
  setIsMobileSheetExpanded,
  onSaveMap,
  onSaveAndCloseMap,
  onClose,
  onRequestClose,
}: UseTopologyPreviewsAndPersistenceParams) {
  const isPreviewingAutoLayout = autoLayoutPreview !== null;

  const hasAutoLayoutTargets =
    projectedTopology.visibleLocations.length +
      projectedTopology.visibleSupernodes.length >=
      2 || projectedTopology.ghostExternalNodes.length > 0;

  const handleStartAutoLayoutPreview = useCallback(() => {
    if (!canAutoLayout || !hasAutoLayoutTargets || effectiveSaving) return;
    const { coords, ghostCoords: nextGhostCoords } = computeScopedAutoLayout({
      projectedTopology,
      footprints: visibleFootprints,
    });
    const wrapRect = canvasWrapRef.current?.getBoundingClientRect();
    const viewBox = computeResponsiveViewBox(
      wrapRect?.width ?? 0,
      wrapRect?.height ?? 0
    );
    const fit = computeViewportFitForCoords({
      coords,
      ghostCoords: nextGhostCoords,
      footprints: visibleFootprints,
      viewBox,
      isMobileViewport,
    });
    setContextMenu(null);
    setInlineEdgeEdit(null);
    setStatusNotice(null);
    setNodeDrag(null);
    setLinkDrag(null);
    setPortReassignDrag(null);
    setReconcilePreview(null);
    setIsConsistencyPanelOpen(false);
    setAutoLayoutPreview((prev) => ({
      containerId: currentContainerId,
      coords,
      ghostCoords: nextGhostCoords,
      priorPan: prev ? prev.priorPan : { ...pan },
      priorZoom: prev ? prev.priorZoom : zoom,
    }));
    setPan(fit.pan);
    setZoom(fit.zoom);
  }, [
    canAutoLayout,
    hasAutoLayoutTargets,
    effectiveSaving,
    projectedTopology,
    visibleFootprints,
    isMobileViewport,
    currentContainerId,
    pan,
    zoom,
    canvasWrapRef,
    setAutoLayoutPreview,
    setContextMenu,
    setInlineEdgeEdit,
    setIsConsistencyPanelOpen,
    setLinkDrag,
    setNodeDrag,
    setPan,
    setPortReassignDrag,
    setReconcilePreview,
    setStatusNotice,
    setZoom,
  ]);

  const handleResetAutoLayoutPreview = useCallback(() => {
    if (!autoLayoutPreview) return;
    setPan(autoLayoutPreview.priorPan);
    setZoom(autoLayoutPreview.priorZoom);
    setAutoLayoutPreview(null);
  }, [autoLayoutPreview, setAutoLayoutPreview, setPan, setZoom]);

  const handleApplyAutoLayoutPreview = useCallback(() => {
    if (!autoLayoutPreview || !canAutoLayout) return;
    const nextGraph = cloneGraph(
      workingContainers,
      workingLocations,
      workingEdges
    );
    for (const loc of nextGraph.locations) {
      if (Object.prototype.hasOwnProperty.call(autoLayoutPreview.coords, loc.id)) {
        const pt = autoLayoutPreview.coords[loc.id];
        loc.ui_x = pt.x;
        loc.ui_y = pt.y;
      }
    }
    for (const cont of nextGraph.containers) {
      if (Object.prototype.hasOwnProperty.call(autoLayoutPreview.coords, cont.id)) {
        const pt = autoLayoutPreview.coords[cont.id];
        cont.ui_x = pt.x;
        cont.ui_y = pt.y;
      }
      if (currentContainerId !== null && cont.id === currentContainerId) {
        cont.ghost_coords = {};
      }
    }
    commitNextGraph(nextGraph, true);
    setAutoLayoutPreview(null);
    setStatusNotice("Applied auto-layout to current view. Save Map to persist.");
  }, [
    autoLayoutPreview,
    canAutoLayout,
    workingContainers,
    workingLocations,
    workingEdges,
    currentContainerId,
    commitNextGraph,
    setAutoLayoutPreview,
    setStatusNotice,
  ]);

  useEffect(() => {
    if (!autoLayoutPreview) return;
    if (!canAutoLayout) {
      setPan(autoLayoutPreview.priorPan);
      setZoom(autoLayoutPreview.priorZoom);
      setAutoLayoutPreview(null);
      return;
    }
    if (autoLayoutPreview.containerId !== currentContainerId) {
      setAutoLayoutPreview(null);
    }
  }, [autoLayoutPreview, canAutoLayout, currentContainerId, setAutoLayoutPreview, setPan, setZoom]);

  useEffect(() => {
    if (reconcilePreview && reconcilePreview.containerId !== currentContainerId) {
      setReconcilePreview(null);
    }
  }, [reconcilePreview, currentContainerId, setReconcilePreview]);

  const handleStartReconcilePreview = useCallback(() => {
    if (
      isMutatingLocked ||
      consistencyReport.proposedAdjustments.length === 0
    ) {
      return;
    }
    if (autoLayoutPreview) {
      setPan(autoLayoutPreview.priorPan);
      setZoom(autoLayoutPreview.priorZoom);
      setAutoLayoutPreview(null);
    }
    setIsConsistencyPanelOpen(false);
    setContextMenu(null);
    setInlineEdgeEdit(null);
    setReconcilePreview({
      containerId: currentContainerId,
      adjustments: consistencyReport.proposedAdjustments,
      byEdgeId: consistencyReport.proposedByEdgeId,
    });
  }, [
    isMutatingLocked,
    consistencyReport,
    autoLayoutPreview,
    currentContainerId,
    setAutoLayoutPreview,
    setContextMenu,
    setInlineEdgeEdit,
    setIsConsistencyPanelOpen,
    setPan,
    setReconcilePreview,
    setZoom,
  ]);

  const handleApplyReconcilePreview = useCallback(() => {
    if (!reconcilePreview || isMutatingLocked) return;
    applyReconciliationAdjustments(reconcilePreview.adjustments);
    setReconcilePreview(null);
  }, [reconcilePreview, isMutatingLocked, applyReconciliationAdjustments, setReconcilePreview]);

  const handleCancelReconcilePreview = useCallback(() => {
    setReconcilePreview(null);
  }, [setReconcilePreview]);

  const handleApplySingleAdjustment = useCallback(
    (adj: ReconciliationAdjustment) => {
      if (effectiveMutatingLocked) return;
      applyReconciliationAdjustments([adj]);
    },
    [effectiveMutatingLocked, applyReconciliationAdjustments]
  );

  const handleMarkNonEuclidean = useCallback(
    (edgeId: string) => {
      if (effectiveMutatingLocked) return;
      handlePatchEdgePair(edgeId, { distance_mode: "non_euclidean" });
    },
    [effectiveMutatingLocked, handlePatchEdgePair]
  );

  const handleJumpToDiagnostic = useCallback(
    (diag: EdgeConsistencyDiagnostic) => {
      setIsConsistencyPanelOpen(false);
      if (
        diag.kind === "anchor_invalid" ||
        diag.kind === "anchor_disconnected"
      ) {
        if (diag.scopeContainerId !== currentContainerId) {
          handleJumpToContainer(diag.scopeContainerId, diag.fromLocationId);
        } else {
          setSelectedContainerId(null);
          setSelectedGhostLocId(null);
          setSelectedEdgeState(null);
          setSelectedLocId(diag.fromLocationId);
        }
        return;
      }
      if (diag.scopeContainerId !== currentContainerId) {
        handleJumpToContainer(diag.scopeContainerId);
      }
      selectEdgePair(diag.primaryEdgeId);
    },
    [
      currentContainerId,
      handleJumpToContainer,
      selectEdgePair,
      setIsConsistencyPanelOpen,
      setSelectedContainerId,
      setSelectedEdgeState,
      setSelectedGhostLocId,
      setSelectedLocId,
    ]
  );

  const capturePendingSelectionSnapshot = () => {
    const selLoc = selectedLocId
      ? workingLocations.find((l) => l.id === selectedLocId) ?? null
      : null;
    const selCont = selectedContainerId
      ? workingContainers.find((c) => c.id === selectedContainerId) ?? null
      : null;
    const curCont = currentContainerId
      ? workingContainers.find((c) => c.id === currentContainerId) ?? null
      : null;
    pendingSaveSelectionRef.current = {
      selectedLoc: selLoc
        ? { name: selLoc.name, container_id: selLoc.container_id ?? null }
        : null,
      selectedCont: selCont
        ? {
            name: selCont.name,
            parent_container_id: selCont.parent_container_id ?? null,
            depth: selCont.depth,
          }
        : null,
      currentCont: curCont
        ? {
            name: curCont.name,
            parent_container_id: curCont.parent_container_id ?? null,
            depth: curCont.depth,
          }
        : null,
    };
  };

  const runMapPersist = async (
    persistFn: (graph: GraphSnapshot) => Promise<boolean | void> | boolean | void
  ): Promise<boolean> => {
    if (effectiveMutatingLocked || hasBlockingErrors || effectiveSaving) {
      return false;
    }
    capturePendingSelectionSnapshot();
    setInternalSaving(true);
    setSaveError(null);
    try {
      const result = await persistFn(
        cloneGraph(workingContainers, workingLocations, workingEdges)
      );
      if (result === false) {
        return false;
      }
      if (!isControlledExternally) {
        setInternalDirty(false);
        setUndoStack([]);
      }
      setStatusNotice("Map saved.");
      return true;
    } catch (err: unknown) {
      setSaveError(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setInternalSaving(false);
    }
  };

  const handleSaveClick = async (): Promise<boolean> => {
    if (!onSaveMap) return false;
    return runMapPersist(onSaveMap);
  };

  const canSaveAndClose = Boolean(onSaveAndCloseMap || onRequestClose || onClose);

  const handleSaveAndCloseClick = async (): Promise<void> => {
    if (onSaveAndCloseMap) {
      await runMapPersist(onSaveAndCloseMap);
      return;
    }
    const saved = await handleSaveClick();
    if (saved) {
      (onRequestClose ?? onClose)?.();
    }
  };

  // Global Delete-key removal for selected location, hub, container, or link pair (Undo-backed)
  const hasBlockingOverlayOpen = Boolean(
    inlineEdgeEdit ||
      contextMenu ||
      hubCollisionModal ||
      emptyCanvasModal ||
      groupModal ||
      standaloneContainerModal ||
      promotionPrompt ||
      iconBrowserTarget
  );

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (
        e.key === "Escape" &&
        !e.repeat &&
        (isConsistencyPanelOpen || Boolean(reconcilePreview)) &&
        !hasBlockingOverlayOpen &&
        !isEditableKeyboardTarget(e.target, topologyRootRef.current) &&
        !isEditableKeyboardTarget(
          typeof document !== "undefined" ? document.activeElement : null,
          topologyRootRef.current
        )
      ) {
        e.preventDefault();
        if (isConsistencyPanelOpen) setIsConsistencyPanelOpen(false);
        if (reconcilePreview) setReconcilePreview(null);
        return;
      }
      if (
        e.key === "Escape" &&
        !e.repeat &&
        isPreviewingAutoLayout &&
        !hasBlockingOverlayOpen &&
        !isEditableKeyboardTarget(e.target, topologyRootRef.current) &&
        !isEditableKeyboardTarget(
          typeof document !== "undefined" ? document.activeElement : null,
          topologyRootRef.current
        )
      ) {
        e.preventDefault();
        handleResetAutoLayoutPreview();
        return;
      }
      if (effectiveMutatingLocked || effectiveSaving || hasBlockingOverlayOpen) {
        return;
      }
      if (
        isEditableKeyboardTarget(e.target, topologyRootRef.current) ||
        isEditableKeyboardTarget(
          typeof document !== "undefined" ? document.activeElement : null,
          topologyRootRef.current
        )
      ) {
        return;
      }

      if (
        (e.ctrlKey || e.metaKey) &&
        !e.altKey &&
        !e.shiftKey &&
        e.key.toLowerCase() === "z" &&
        !e.repeat
      ) {
        if (undoStackLength > 0) {
          e.preventDefault();
          handleUndo();
        }
        return;
      }

      if (
        e.key !== "Delete" ||
        e.repeat ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        e.shiftKey
      ) {
        return;
      }

      if (selectedEdgeState?.kind === "pair") {
        e.preventDefault();
        const check = canDeleteEdge(selectedEdgeState.edgeId);
        if (!check.allowed) {
          if (check.reason) setStatusNotice(check.reason);
          return;
        }
        handleDeleteEdge(selectedEdgeState.edgeId);
        return;
      }

      if (selectedGhostLocId) {
        e.preventDefault();
        setStatusNotice(
          "External ghost nodes are read-only here — delete the dashed boundary link line instead, or jump to its home container."
        );
        return;
      }

      if (selectedContainerId) {
        e.preventDefault();
        const check = canDeleteContainer(selectedContainerId);
        if (!check.allowed) {
          if (check.reason) setStatusNotice(check.reason);
          return;
        }
        handleDeleteContainer(selectedContainerId);
        return;
      }

      if (selectedLocId) {
        e.preventDefault();
        const check = canDeleteLocation(selectedLocId);
        if (!check.allowed) {
          if (check.reason) setStatusNotice(check.reason);
          return;
        }
        handleDeleteLocation(selectedLocId);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    effectiveMutatingLocked,
    isConsistencyPanelOpen,
    reconcilePreview,
    isPreviewingAutoLayout,
    handleResetAutoLayoutPreview,
    effectiveSaving,
    hasBlockingOverlayOpen,
    selectedEdgeState,
    selectedGhostLocId,
    selectedContainerId,
    selectedLocId,
    canDeleteEdge,
    canDeleteContainer,
    canDeleteLocation,
    handleDeleteEdge,
    handleDeleteContainer,
    handleDeleteLocation,
    undoStackLength,
    handleUndo,
    setIsConsistencyPanelOpen,
    setReconcilePreview,
    setStatusNotice,
    topologyRootRef,
  ]);

  const handleCloseClick = () => {
    if (onRequestClose) {
      onRequestClose();
      return;
    }
    if (!onClose) return;
    if (
      !isControlledExternally &&
      effectiveDirty &&
      typeof window !== "undefined" &&
      !window.confirm("You have unsaved map edits. Discard changes and close?")
    ) {
      return;
    }
    onClose();
  };

  const openContextMenuAt = (
    e: React.MouseEvent,
    target: MapContextMenuState["target"]
  ) => {
    e.preventDefault();
    e.stopPropagation();
    if (effectiveMutatingLocked) return;
    const wrapRect = canvasWrapRef.current?.getBoundingClientRect();
    const relX = wrapRect ? e.clientX - wrapRect.left : 24;
    const relY = wrapRect ? e.clientY - wrapRect.top : 24;
    const clampedX = wrapRect
      ? Math.max(8, Math.min(wrapRect.width - 230, relX))
      : relX;
    const clampedY = wrapRect
      ? Math.max(8, Math.min(wrapRect.height - 200, relY))
      : relY;
    setContextMenu({ x: clampedX, y: clampedY, target });
  };

  const openEdgeInDrawer = useCallback(
    (edgeId: string, groupedEdgeIds?: string[]) => {
      if (groupedEdgeIds && groupedEdgeIds.length > 0) {
        const pairs = resolveBundleLinkPairs(groupedEdgeIds, workingEdges);
        if (pairs.length > 1) {
          selectEdgeBundle(groupedEdgeIds);
          return;
        }
      }
      selectEdgePair(edgeId);
    },
    [workingEdges, selectEdgeBundle, selectEdgePair]
  );

  useEffect(() => {
    if (!hasDetailsOpen) {
      setIsMobileSheetExpanded(false);
    }
  }, [hasDetailsOpen, setIsMobileSheetExpanded]);

  const handleMoveOutToParent = useCallback(
    (kind: "location" | "container", id: string) => {
      const parentId =
        kind === "location"
          ? locationMap.get(id)?.container_id
          : containerMap.get(id)?.parent_container_id;
      const grandParentId = parentId
        ? containerMap.get(parentId)?.parent_container_id ?? null
        : null;
      executeImmediateContainerMove(kind, id, grandParentId);
    },
    [locationMap, containerMap, executeImmediateContainerMove]
  );

  const handleQuickAddElement = useCallback(
    (kind: PaletteItemKind) => createStandaloneAt(kind, -pan.x + 55, -pan.y + 35),
    [createStandaloneAt, pan.x, pan.y]
  );


  return {
    hasAutoLayoutTargets,
    handleStartAutoLayoutPreview,
    handleResetAutoLayoutPreview,
    handleApplyAutoLayoutPreview,
    handleStartReconcilePreview,
    handleApplyReconcilePreview,
    handleCancelReconcilePreview,
    handleApplySingleAdjustment,
    handleMarkNonEuclidean,
    handleJumpToDiagnostic,
    handleSaveClick,
    canSaveAndClose,
    handleSaveAndCloseClick,
    handleCloseClick,
    openContextMenuAt,
    openEdgeInDrawer,
    handleMoveOutToParent,
    handleQuickAddElement,
  };
}
