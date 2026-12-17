import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  ExternalMapFocusHighlight,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationOverrideOptions,
  LocationProp,
  LoreNode,
  MapExternalFocusRequest,
  MechanicsTopicId,
  PartyRecord,
  WorldMediaItem,
} from "../types";
import type { MapMoveController } from "../utils/mapMovementResolver";
import type { CampaignSpatialAccessContext } from "../utils/spatialAccessHelpers";
import type { WorldPromptContext } from "./map/MapDetailsDrawer";
import type { PropTransferTarget } from "./map/MapPropsSection";
import type {
  EmptyCanvasLinkState,
  GroupIntoContainerState,
  MapContextMenuState,
  StandaloneContainerCreateState,
} from "./map/MapDialogs";
import { computeScopedAutoLayout, computeViewportFitForCoords } from "./map/mapAutoLayout";
import { MapPaletteBar, PALETTE_DRAG_MIME, type PaletteItemKind } from "./map/MapPaletteBar";
import { MapConsistencyPanel } from "./map/MapConsistencyPanel";
import { SpatialTopologyCanvas } from "./map/SpatialTopologyCanvas";
import { TopologyHeaderToolbar } from "./map/TopologyHeaderToolbar";
import { useTopologyMutations } from "./map/useTopologyMutations";
import { useTopologyPointerDrag } from "./map/useTopologyPointerDrag";
import {
  COMPASS_ANGLES,
  COMPASS_ORDER,
  CONTAINER_DEPTH_LABELS,
  DEFAULT_FALLBACK_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  OPPOSITE_COMPASS,
  areGraphSnapshotsEqual,
  buildContainerBreadcrumbChain,
  clientToWorldPoint,
  cloneGraph,
  computeDynamicPortalIds,
  computeFullMapCoords,
  computeGhostNodeCoords,
  computePromotionCandidates,
  inferCompassDirection,
  pickCompassSlot,
  projectTopologyForDepth,
  resolveBundleLinkPairs,
  resolveInitialMapFocus,
  type GraphSnapshot,
  type InitialMapFocus,
  type LinkDragState,
  type NodeDragState,
  type PortReassignDragState,
  type ProjectedContainerSupernode,
  type ProjectedDepthTopology,
  type ProjectedExternalPortalDestination,
  type ProjectedGhostEdge,
  type ProjectedGhostExternalNode,
  type ProjectedTopologyEdge,
  type PromotionCandidate,
  type PromotionPromptState,
  type SelectedEdgeState,
} from "./map/topologyProjection";
import {
  TopologyDetailsRegion,
  TopologyDialogsHost,
  resolveExternalFocusAction,
  useTopologyPreviewsAndPersistence,
  useTopologyStatusNotice,
  useTopologyViewProjections,
  useTopologyViewportAndFocus,
  type AutoLayoutPreviewState,
  type IconBrowserTargetState,
  type PendingSaveSelectionSnapshot,
  type ReconcilePreviewState,
  type ResolvedExternalFocusAction,
} from "./map/view";

export type { SelectedEdgeState };

export {
  COMPASS_ANGLES, COMPASS_ORDER, CONTAINER_DEPTH_LABELS, OPPOSITE_COMPASS,
  buildContainerBreadcrumbChain, computeDynamicPortalIds, computeFullMapCoords,
  computeGhostNodeCoords, computePromotionCandidates, computeScopedAutoLayout,
  computeViewportFitForCoords, inferCompassDirection, pickCompassSlot,
  projectTopologyForDepth, resolveInitialMapFocus,
  type InitialMapFocus, type ProjectedContainerSupernode, type ProjectedDepthTopology,
  type ProjectedExternalPortalDestination, type ProjectedGhostEdge,
  type ProjectedGhostExternalNode, type ProjectedTopologyEdge,
  type PromotionCandidate, type PromotionPromptState,
};

export interface SpatialTopologyViewProps {
  title?: string;
  containers?: LocationContainer[];
  locations: LocationNode[];
  edges: LocationEdge[];
  activeLocationId: string;
  defaultSelectedLocationId?: string | null;
  presentCharacterLocations?: Record<string, string>;
  mode: "campaign" | "editor";
  worldContext?: WorldPromptContext;
  hasUnsavedChanges?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  saveHandleRef?: React.MutableRefObject<(() => Promise<boolean>) | null>;
  isSavingMap?: boolean;
  onSaveMap?: (graph: GraphSnapshot) => Promise<boolean | void> | boolean | void;
  onSaveAndCloseMap?: (
    graph: GraphSnapshot
  ) => Promise<boolean | void> | boolean | void;
  onChangeGraph?: (next: GraphSnapshot) => void;
  onClose?: () => void;
  onRequestClose?: () => void;
  onReimagineMap?: () => void;
  coLocatedPartyNpcs?: Array<{ id: string; name: string }>;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  isOverriding?: boolean;
  onSaveCampaignLocationLore?: (
    locationId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  unlockLore?: boolean;
  revealedLoreIds?: readonly string[];
  onToggleLoreReveal?: (
    loreId: string,
    revealed: boolean
  ) => Promise<void> | void;
  revealedEdgeIds?: readonly string[];
  onToggleEdgeReveal?: (
    edgeId: string,
    revealed: boolean
  ) => Promise<void> | void;
  revealedPropIds?: readonly string[];
  worldArtifactLore?: LoreNode[];
  propTransferTargets?: PropTransferTarget[];
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onTogglePropReveal?: (
    propId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onTransferProp?: (propId: string, holderId: string) => Promise<void> | void;
  isMutatingLocked?: boolean;
  initialContainerFocus?: "active" | "root";
  externalFocusRequest?: MapExternalFocusRequest | null;
  worldMedia?: WorldMediaItem[];
  defaultStartingCharsByLocationId?: Record<string, string[]>;
  visitedContainerIds?: string[];
  parties?: PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  worldTimestamp?: string | null;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  onSaveWorldToLibrary?: () => void;
  isSaveWorldLocked?: boolean;
  spatialAccessContext?: CampaignSpatialAccessContext | null;
  mapMove?: MapMoveController;
}

const EMPTY_CONTAINERS: LocationContainer[] = [];
const EMPTY_STRINGS: readonly string[] = [];
const EMPTY_NPCS: Array<{ id: string; name: string }> = [];
const EMPTY_LORE: LoreNode[] = [];
const EMPTY_MEDIA: WorldMediaItem[] = [];
const EMPTY_PARTIES: PartyRecord[] = [];
const EMPTY_CHAR_STATES: Record<string, CharacterStateSnapshot> = {};
const EMPTY_CHAR_RECORDS: Record<string, CharacterRecord> = {};

export const SpatialTopologyView: React.FC<SpatialTopologyViewProps> = (props) => {
  const { activeLocationId, defaultSelectedLocationId, presentCharacterLocations, mode, worldContext } = props;
  const propContainers = props.containers ?? EMPTY_CONTAINERS;
  const propLocations = props.locations;
  const propEdges = props.edges;
  const unlockLore = props.unlockLore ?? false;
  const revealedEdgeIds = props.revealedEdgeIds ?? EMPTY_STRINGS;
  const isMutatingLocked = props.isMutatingLocked ?? false;

  // Staged draft state for async editing in campaign (or standalone editor without onChangeGraph)
  const isControlledExternally = mode === "editor" && Boolean(props.onChangeGraph);
  const [draft, setDraft] = useState<GraphSnapshot>(() => cloneGraph(propContainers, propLocations, propEdges));
  const [internalDirty, setInternalDirty] = useState(false);
  const [internalSaving, setInternalSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [undoStack, setUndoStack] = useState<GraphSnapshot[]>([]);

  const baselineContainerIds = useMemo(() => new Set(propContainers.map((c) => c.id)), [propContainers]);
  const baselineLocationIds = useMemo(() => new Set(propLocations.map((l) => l.id)), [propLocations]);
  const baselineSecretEdgeIds = useMemo(
    () => new Set(propEdges.filter((e) => e.is_secret && !e.id.startsWith("new_")).map((e) => e.id)),
    [propEdges]
  );

  // Keep draft synced when props update and no local staged changes are pending
  useEffect(() => {
    if (!isControlledExternally && !internalDirty) {
      setDraft(cloneGraph(propContainers, propLocations, propEdges));
      setSaveError(null);
    }
  }, [isControlledExternally, internalDirty, propContainers, propLocations, propEdges]);

  const workingContainers = isControlledExternally ? propContainers : draft.containers;
  const workingLocations = isControlledExternally ? propLocations : draft.locations;
  const workingEdges = isControlledExternally ? propEdges : draft.edges;
  const worldId =
    worldContext?.worldId || workingLocations[0]?.world_id || workingContainers[0]?.world_id || "world_draft";
  const effectiveDirty = isControlledExternally ? Boolean(props.hasUnsavedChanges) : internalDirty;
  const { statusNotice, setStatusNotice } = useTopologyStatusNotice(effectiveDirty);
  const effectiveSaving = Boolean(props.isSavingMap) || internalSaving;
  const onDirtyChangeRef = props.onDirtyChange;

  useEffect(() => {
    onDirtyChangeRef?.(effectiveDirty);
  }, [effectiveDirty, onDirtyChangeRef]);

  useEffect(() => {
    return () => {
      onDirtyChangeRef?.(false);
    };
  }, [onDirtyChangeRef]);
  const propBaseline = useMemo<GraphSnapshot>(
    () => ({ containers: propContainers, locations: propLocations, edges: propEdges }),
    [propContainers, propLocations, propEdges]
  );

  const [autoLayoutPreview, setAutoLayoutPreview] = useState<AutoLayoutPreviewState | null>(null);
  const [reconcilePreview, setReconcilePreview] = useState<ReconcilePreviewState | null>(null);
  const [isConsistencyPanelOpen, setIsConsistencyPanelOpen] = useState(false);
  const [autoSyncConsistency, setAutoSyncConsistency] = useState(false);
  const canInspectConsistency = mode === "editor" || unlockLore;
  const canAutoLayout = (mode === "editor" || unlockLore) && !isMutatingLocked;
  const isPreviewingAutoLayout = autoLayoutPreview !== null;
  const effectiveMutatingLocked = isMutatingLocked || isPreviewingAutoLayout || Boolean(reconcilePreview);

  useEffect(() => {
    if (!canInspectConsistency) {
      setIsConsistencyPanelOpen(false);
      setReconcilePreview(null);
    }
  }, [canInspectConsistency]);

  const [inlineEdgeEdit, setInlineEdgeEdit] = useState<{ edgeId: string; midX: number; midY: number; value: string } | null>(null);
  const [contextMenu, setContextMenu] = useState<MapContextMenuState | null>(null);

  const onChangeGraph = props.onChangeGraph;

  const commitNextGraph = useCallback(
    (next: GraphSnapshot, pushUndo = true) => {
      if (pushUndo) {
        const snapshotBefore = cloneGraph(workingContainers, workingLocations, workingEdges);
        setUndoStack((prev) => [...prev.slice(-49), snapshotBefore]);
      }
      setSaveError(null);
      if (isControlledExternally && onChangeGraph) {
        onChangeGraph(next);
      } else {
        setDraft(next);
        setInternalDirty(true);
      }
    },
    [isControlledExternally, onChangeGraph, workingContainers, workingLocations, workingEdges]
  );

  const handleUndo = useCallback(() => {
    if (undoStack.length === 0 || effectiveMutatingLocked) return;
    const prev = undoStack[undoStack.length - 1];
    setUndoStack(undoStack.slice(0, -1));
    setInlineEdgeEdit(null);
    setContextMenu(null);
    if (isControlledExternally && onChangeGraph) {
      onChangeGraph(prev);
    } else {
      setDraft(prev);
      setInternalDirty(!areGraphSnapshotsEqual(prev, propBaseline));
    }
    setStatusNotice("Reverted last map action.");
  }, [undoStack, effectiveMutatingLocked, isControlledExternally, onChangeGraph, propBaseline, setStatusNotice]);

  // Resolve initial container scope and viewport center once on mount
  const [initialFocus] = useState<InitialMapFocus>(() =>
    (props.initialContainerFocus ?? "active") === "root"
      ? { currentContainerId: null, focalLocationId: null, pan: { x: 0, y: 0 } }
      : resolveInitialMapFocus(propContainers, propLocations, activeLocationId)
  );
  const [initialFocusAction] = useState<ResolvedExternalFocusAction | null>(() => {
    if (!props.externalFocusRequest) return null;
    return resolveExternalFocusAction(props.externalFocusRequest, {
      locationMap: new Map(propLocations.map((l) => [l.id, l])),
      containerMap: new Map(propContainers.map((c) => [c.id, c])),
      workingEdges: propEdges,
      currentContainerId: initialFocus.currentContainerId,
      fullMapCoords: {},
      ghostCoords: {},
    });
  });

  const [selectedLocId, setSelectedLocId] = useState<string | null>(() =>
    props.externalFocusRequest?.kind === "transit"
      ? null
      : initialFocusAction?.selectedLocId !== undefined
      ? initialFocusAction.selectedLocId
      : defaultSelectedLocationId === null
      ? null
      : defaultSelectedLocationId || activeLocationId || propLocations[0]?.id || null
  );
  const [selectedContainerId, setSelectedContainerId] = useState<string | null>(
    () => initialFocusAction?.selectedContainerId ?? null
  );
  const [selectedGhostLocId, setSelectedGhostLocId] = useState<string | null>(
    () => initialFocusAction?.selectedGhostLocId ?? null
  );
  const [selectedEdgeState, setSelectedEdgeState] = useState<SelectedEdgeState | null>(
    () => initialFocusAction?.selectedEdgeState ?? null
  );
  const [externalFocusHighlight, setExternalFocusHighlight] =
    useState<ExternalMapFocusHighlight | null>(
      () => initialFocusAction?.highlight ?? null
    );

  const selectEdgePair = useCallback((edgeId: string, returnBundleEdgeIds?: string[]) => {
    setExternalFocusHighlight(null);
    setSelectedLocId(null);
    setSelectedContainerId(null);
    setSelectedGhostLocId(null);
    setInlineEdgeEdit(null);
    setContextMenu(null);
    setSelectedEdgeState({ kind: "pair", edgeId, returnBundleEdgeIds });
  }, []);

  const selectEdgeBundle = useCallback(
    (edgeIds: string[]) => {
      setExternalFocusHighlight(null);
      setSelectedLocId(null);
      setSelectedContainerId(null);
      setSelectedGhostLocId(null);
      setInlineEdgeEdit(null);
      setContextMenu(null);
      const pairs = resolveBundleLinkPairs(edgeIds, workingEdges);
      if (pairs.length === 1) {
        setSelectedEdgeState({ kind: "pair", edgeId: pairs[0].primary.id });
      } else if (pairs.length > 1) {
        setSelectedEdgeState({ kind: "bundle", edgeIds });
      }
    },
    [workingEdges]
  );

  const clearAllSelection = useCallback(() => {
    setExternalFocusHighlight(null);
    setSelectedLocId(null);
    setSelectedContainerId(null);
    setSelectedGhostLocId(null);
    setSelectedEdgeState(null);
  }, []);

  const [currentContainerId, setCurrentContainerId] = useState<string | null>(
    () =>
      initialFocusAction
        ? initialFocusAction.targetContainerId
        : initialFocus.currentContainerId
  );
  const [hoveredNodeKey, setHoveredNodeKey] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState<{ x: number; y: number }>(initialFocus.pan);
  const panDragRef = useRef({
    active: false, moved: false, button: 0, startClientX: 0, startClientY: 0, origPanX: 0, origPanY: 0,
  });

  const [nodeDrag, setNodeDrag] = useState<NodeDragState | null>(null);
  const [linkDrag, setLinkDrag] = useState<LinkDragState | null>(null);
  const [portReassignDrag, setPortReassignDrag] = useState<PortReassignDragState | null>(null);
  const [emptyCanvasModal, setEmptyCanvasModal] = useState<EmptyCanvasLinkState | null>(null);
  const [groupModal, setGroupModal] = useState<GroupIntoContainerState | null>(null);
  const [standaloneContainerModal, setStandaloneContainerModal] = useState<StandaloneContainerCreateState | null>(null);
  const [promotionPrompt, setPromotionPrompt] = useState<PromotionPromptState | null>(null);
  const [iconBrowserTarget, setIconBrowserTarget] = useState<IconBrowserTargetState | null>(null);

  const usedMapIconKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const loc of workingLocations) if (loc.icon) keys.add(loc.icon);
    for (const cont of workingContainers) if (cont.icon) keys.add(cont.icon);
    return Array.from(keys);
  }, [workingLocations, workingContainers]);

  const topologyRootRef = useRef<HTMLDivElement | null>(null);
  const canvasWrapRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const viewportGroupRef = useRef<SVGGElement | null>(null);
  const pendingSaveSelectionRef = useRef<PendingSaveSelectionSnapshot | null>(null);

  // Step 1: Projections, validation, consistency analysis, and coordinates
  const proj = useTopologyViewProjections({
    mode, workingContainers, workingLocations, workingEdges, propLocations, propEdges,
    activeLocationId, presentCharacterLocations, currentContainerId, selectedLocId,
    selectedContainerId, selectedGhostLocId, setSelectedGhostLocId, selectedEdgeState,
    autoLayoutPreview, nodeDrag, canInspectConsistency, unlockLore, revealedEdgeIds,
    parties: props.parties, characterStates: props.characterStates, characterRecords: props.characterRecords,
  });

  // Step 2: Topology graph mutations
  const mut = useTopologyMutations({
    worldId, mode, propContainers, propLocations, workingContainers, workingLocations,
    workingEdges, baselineContainerIds, currentContainerId, containerMap: proj.containerMap,
    locationMap: proj.locationMap, occupiedSlotsByLocId: proj.occupiedSlotsByLocId,
    projectedTopology: proj.projectedTopology, fullMapCoords: proj.fullMapCoords,
    selectedLocId, selectedContainerId, isMutatingLocked: effectiveMutatingLocked,
    commitNextGraph, setSelectedContainerId, setSelectedLocId, setStatusNotice,
    emptyCanvasModal, setEmptyCanvasModal,
    groupModal, setGroupModal, standaloneContainerModal, setStandaloneContainerModal,
    onEdgesRemoved: (removedIds) => {
      setInlineEdgeEdit((prev) => (prev && removedIds.has(prev.edgeId) ? null : prev));
      setSelectedEdgeState((prev) => {
        if (!prev) return null;
        if (prev.kind === "pair" && removedIds.has(prev.edgeId)) {
          return prev.returnBundleEdgeIds?.some((id) => !removedIds.has(id))
            ? { kind: "bundle", edgeIds: prev.returnBundleEdgeIds.filter((id) => !removedIds.has(id)) }
            : null;
        }
        if (prev.kind === "bundle") {
          const remaining = prev.edgeIds.filter((id) => !removedIds.has(id));
          return remaining.length > 0 ? { kind: "bundle", edgeIds: remaining } : null;
        }
        return prev;
      });
    },
    setPromotionPrompt, autoSyncConsistency: canInspectConsistency && autoSyncConsistency,
    unlockLore, revealedEdgeIds,
  });

  const handleUserSelectLocId = useCallback(
    (next: React.SetStateAction<string | null>) => {
      setExternalFocusHighlight(null);
      setSelectedLocId(next);
    },
    []
  );
  const handleUserSelectContainerId = useCallback(
    (next: React.SetStateAction<string | null>) => {
      setExternalFocusHighlight(null);
      setSelectedContainerId(next);
    },
    []
  );
  const handleUserSelectGhostLocId = useCallback(
    (next: React.SetStateAction<string | null>) => {
      setExternalFocusHighlight(null);
      setSelectedGhostLocId(next);
    },
    []
  );

  // Step 3: Viewport navigation, focus, selection sync, and ghost positioning
  const vp = useTopologyViewportAndFocus({
    mode, workingContainers, workingLocations, workingEdges, currentContainerId,
    setCurrentContainerId, selectedLocId, setSelectedLocId, selectedContainerId,
    setSelectedContainerId, selectedGhostLocId, setSelectedGhostLocId, selectedEdgeState,
    setSelectedEdgeState, inlineEdgeEdit, setInlineEdgeEdit, setContextMenu,
    setAutoLayoutPreview, setReconcilePreview, setIsConsistencyPanelOpen,
    fullMapCoords: proj.fullMapCoords, ghostCoords: proj.ghostCoords,
    containerMap: proj.containerMap, locationMap: proj.locationMap,
    selectedContainer: proj.selectedContainer, selectedLocation: proj.selectedLocation,
    activeLoc: proj.activeLoc, reachabilityReport: proj.reachabilityReport,
    externalFocusRequest: props.externalFocusRequest ?? null,
    projectedLocationVisibleNodeId: proj.projectedTopology.locationVisibleNodeId,
    setExternalFocusHighlight,
    effectiveMutatingLocked, zoom, setZoom, setPan,
    pendingSaveSelectionRef, patchContainer: mut.patchContainer,
  });

  // Step 4: Canvas pointer drags for nodes, containers, compass ports, and edge slot reassignment
  useTopologyPointerDrag({
    nodeDrag, setNodeDrag, linkDrag, setLinkDrag, portReassignDrag, setPortReassignDrag,
    occupiedSlotsByLocId: proj.occupiedSlotsByLocId, onReassignEdgeSlot: mut.handleReassignEdgeSlot,
    onSelectEdgePair: selectEdgePair, pan, zoom, svgRef, viewportGroupRef,
    projectedTopology: proj.projectedTopology, fullMapCoords: proj.fullMapCoords,
    currentContainerId, workingContainers, workingLocations, workingEdges,
    selectedEdgeId: selectedEdgeState?.kind === "pair" ? selectedEdgeState.edgeId : null,
    mode, propContainers,
    propLocations, locationMap: proj.locationMap, containerMap: proj.containerMap,
    setSelectedContainerId: handleUserSelectContainerId,
    setSelectedLocId: handleUserSelectLocId,
    setSelectedGhostLocId: handleUserSelectGhostLocId,
    onMoveGhostNode: vp.handleMoveGhostNode, setStatusNotice, setGroupModal,
    setEmptyCanvasModal, executeImmediateContainerMove: mut.executeImmediateContainerMove,
    patchLocation: mut.patchLocation, patchContainer: mut.patchContainer,
    initiateConnection: mut.initiateConnection, canAddContainerHere: mut.canAddContainerHere,
    availableContainerDepthsHere: mut.availableContainerDepthsHere,
  });

  // Step 5: Auto-layout / reconciliation previews, save flow, keyboard shortcuts, and view actions
  const actions = useTopologyPreviewsAndPersistence({
    isControlledExternally, effectiveDirty, effectiveSaving, effectiveMutatingLocked,
    isMutatingLocked, hasBlockingErrors: proj.hasBlockingErrors, canAutoLayout,
    workingContainers, workingLocations, workingEdges, currentContainerId,
    containerMap: proj.containerMap, locationMap: proj.locationMap,
    projectedTopology: proj.projectedTopology, visibleFootprints: proj.visibleFootprints,
    consistencyReport: proj.consistencyReport, emptyCanvasModal, contextMenu, setContextMenu,
    groupModal, standaloneContainerModal, promotionPrompt,
    iconBrowserTarget, inlineEdgeEdit, setInlineEdgeEdit, autoLayoutPreview,
    setAutoLayoutPreview, reconcilePreview, setReconcilePreview, isConsistencyPanelOpen,
    setIsConsistencyPanelOpen, setStatusNotice, setInternalSaving, setSaveError,
    setInternalDirty, undoStackLength: undoStack.length, setUndoStack, setNodeDrag,
    setLinkDrag, setPortReassignDrag, selectedEdgeState, setSelectedEdgeState,
    selectedGhostLocId, setSelectedGhostLocId, selectedContainerId, setSelectedContainerId,
    selectedLocId, setSelectedLocId, isMobileViewport: vp.isMobileViewport, pan, setPan,
    zoom, setZoom, topologyRootRef, canvasWrapRef, pendingSaveSelectionRef,
    commitNextGraph, handleUndo, handleJumpToContainer: vp.handleJumpToContainer,
    selectEdgePair, selectEdgeBundle, createStandaloneAt: mut.createStandaloneAt,
    executeImmediateContainerMove: mut.executeImmediateContainerMove,
    applyReconciliationAdjustments: mut.applyReconciliationAdjustments,
    handlePatchEdgePair: mut.handlePatchEdgePair, canDeleteEdge: mut.canDeleteEdge,
    canDeleteContainer: mut.canDeleteContainer, canDeleteLocation: mut.canDeleteLocation,
    handleDeleteEdge: mut.handleDeleteEdge, handleDeleteContainer: mut.handleDeleteContainer,
    handleDeleteLocation: mut.handleDeleteLocation, hasDetailsOpen: proj.hasDetailsOpen,
    setIsMobileSheetExpanded: vp.setIsMobileSheetExpanded, onSaveMap: props.onSaveMap,
    onSaveAndCloseMap: props.onSaveAndCloseMap, onClose: props.onClose, onRequestClose: props.onRequestClose,
  });

  const latestMapSaveRef = useRef(actions.handleSaveClick);
  latestMapSaveRef.current = actions.handleSaveClick;
  const saveHandleRef = props.saveHandleRef;
  useEffect(() => {
    if (!saveHandleRef) return;
    const runner = () => latestMapSaveRef.current();
    saveHandleRef.current = runner;
    return () => {
      if (saveHandleRef.current === runner) {
        saveHandleRef.current = null;
      }
    };
  }, [saveHandleRef]);

  const sharedGraph = {
    mode, unlockLore, workingEdges, locationMap: proj.locationMap, projectedTopology: proj.projectedTopology,
  };

  return (
    <div
      ref={topologyRootRef}
      style={{ display: "flex", flexDirection: "column", height: "100%", gap: 10, flex: 1, minHeight: 0 }}
      onClick={() => {
        if (contextMenu) setContextMenu(null);
        if (isConsistencyPanelOpen) setIsConsistencyPanelOpen(false);
      }}
    >
      <TopologyHeaderToolbar
        title={props.title} locationsCount={workingLocations.length} edgesCount={workingEdges.length}
        containersCount={workingContainers.length} onReimagineMap={props.onReimagineMap}
        hasSaveMap={Boolean(props.onSaveMap)} effectiveDirty={effectiveDirty}
        hasBlockingErrors={proj.hasBlockingErrors} effectiveSaving={effectiveSaving}
        isMutatingLocked={effectiveMutatingLocked} validationSummary={proj.validationSummary}
        handleSaveClick={actions.handleSaveClick}
        handleSaveAndCloseClick={actions.canSaveAndClose ? actions.handleSaveAndCloseClick : undefined}
        onClose={props.onClose} handleCloseClick={actions.handleCloseClick}
        currentContainerId={currentContainerId} projectedTopology={proj.projectedTopology}
        drillIntoContainer={vp.drillIntoContainer} searchLocations={workingLocations}
        searchContainers={workingContainers} activeLocationId={proj.activeLoc?.id}
        onFocusSearchResult={vp.handleFocusSearchResult} isMobileViewport={vp.isMobileViewport}
        canAutoLayout={canAutoLayout} autoLayoutDisabled={!actions.hasAutoLayoutTargets}
        isAutoLayoutPreviewing={isPreviewingAutoLayout} onPreviewAutoLayout={actions.handleStartAutoLayoutPreview}
        consistencyIssueCount={
          canInspectConsistency
            ? proj.worldConsistencySummary.totalErrors + proj.worldConsistencySummary.totalWarnings + proj.worldConsistencySummary.totalInfos
            : 0
        }
        consistencyErrorCount={canInspectConsistency ? proj.worldConsistencySummary.totalErrors : 0}
        isConsistencyPanelOpen={canInspectConsistency && isConsistencyPanelOpen}
        onToggleConsistencyPanel={canInspectConsistency ? () => setIsConsistencyPanelOpen((prev) => !prev) : undefined}
        onSaveWorldToLibrary={props.onSaveWorldToLibrary}
        isSaveWorldLocked={props.isSaveWorldLocked ?? isMutatingLocked}
        consistencyPopover={
          canInspectConsistency ? (
            <MapConsistencyPanel
              isOpen={isConsistencyPanelOpen} currentContainerId={currentContainerId}
              currentReport={proj.consistencyReport} worldSummary={proj.worldConsistencySummary}
              isMutatingLocked={effectiveMutatingLocked} isPreviewingReconcile={Boolean(reconcilePreview)}
              autoSyncEnabled={autoSyncConsistency} onToggleAutoSync={setAutoSyncConsistency}
              onStartReconcilePreview={actions.handleStartReconcilePreview}
              onApplySingleAdjustment={actions.handleApplySingleAdjustment}
              onMarkNonEuclidean={actions.handleMarkNonEuclidean}
              onJumpToDiagnostic={actions.handleJumpToDiagnostic}
              onClose={() => setIsConsistencyPanelOpen(false)}
            />
          ) : null
        }
      />

      <MapPaletteBar
        canAddContainerHere={mut.canAddContainerHere} isMutatingLocked={isMutatingLocked}
        isReadOnlyPreview={isPreviewingAutoLayout} undoCount={undoStack.length} onUndo={handleUndo}
        onQuickAdd={actions.handleQuickAddElement} unreachableCount={proj.reachabilityReport.unreachableIds.length}
        validationMessage={proj.paletteValidationMessage} onFocusInvalid={vp.handleFocusInvalid}
      />

      {saveError && (
        <div
          role="alert"
          style={{
            color: "#fda4af", background: "rgba(244, 63, 94, 0.12)", border: "1px solid rgba(244, 63, 94, 0.4)",
            borderRadius: 6, padding: "6px 10px", fontSize: "0.75rem", display: "flex",
            alignItems: "center", justifyContent: "space-between", gap: 8, flexShrink: 0,
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <AlertCircle size={14} /> {saveError}
          </span>
          <button type="button" className="btn" style={{ padding: "1px 6px", fontSize: "0.68rem" }} onClick={() => setSaveError(null)}>
            Dismiss
          </button>
        </div>
      )}

      <div className="map-topology-split">
        <div
          ref={canvasWrapRef}
          className="map-canvas-wrap"
          onDragOver={(e) => {
            if (effectiveMutatingLocked) return;
            if (e.dataTransfer.types.includes(PALETTE_DRAG_MIME)) {
              e.preventDefault();
              e.dataTransfer.dropEffect = "copy";
            }
          }}
          onDrop={(e) => {
            if (effectiveMutatingLocked) return;
            const rawKind = e.dataTransfer.getData(PALETTE_DRAG_MIME) as PaletteItemKind;
            if (!rawKind) return;
            e.preventDefault();
            const wpt = clientToWorldPoint(
              e.clientX, e.clientY, svgRef.current, viewportGroupRef.current, pan, zoom
            );
            mut.createStandaloneAt(rawKind, wpt.x, wpt.y);
          }}
        >
          <SpatialTopologyCanvas
            {...sharedGraph}
            svgRef={svgRef} canvasWrapRef={canvasWrapRef} viewportGroupRef={viewportGroupRef}
            panDragRef={panDragRef} zoom={zoom} setZoom={setZoom} pan={pan} setPan={setPan}
            nodeDrag={nodeDrag} setNodeDrag={setNodeDrag} linkDrag={linkDrag} setLinkDrag={setLinkDrag}
            portReassignDrag={portReassignDrag} setPortReassignDrag={setPortReassignDrag}
            hoveredNodeKey={hoveredNodeKey} setHoveredNodeKey={setHoveredNodeKey}
            fullMapCoords={proj.fullMapCoords} ghostCoords={proj.ghostCoords}
            selectedContainer={proj.selectedContainer} selectedLocation={proj.selectedLocation}
            selectedGhostLocId={selectedGhostLocId} activeLoc={proj.activeLoc}
            activeNeighborIds={proj.activeNeighborIds} unreachableSet={proj.unreachableSet}
            occupiedSlotsByLocId={proj.occupiedSlotsByLocId} isMutatingLocked={effectiveMutatingLocked}
            inlineEdgeEdit={inlineEdgeEdit} setInlineEdgeEdit={setInlineEdgeEdit}
            statusNotice={statusNotice} setStatusNotice={setStatusNotice}
            setSelectedLocId={handleUserSelectLocId} setSelectedContainerId={handleUserSelectContainerId}
            setSelectedGhostLocId={handleUserSelectGhostLocId} selectedEdgeState={selectedEdgeState}
            onSelectEdgePair={(edgeId) => selectEdgePair(edgeId)} onSelectEdgeBundle={selectEdgeBundle}
            onClearEdgeSelection={() => {
              setExternalFocusHighlight(null);
              setSelectedEdgeState(null);
            }} setContextMenu={setContextMenu}
            openContextMenuAt={actions.openContextMenuAt} handleUpdateEdgeDistance={mut.handleUpdateEdgeDistance}
            handleDeleteEdge={mut.handleDeleteEdge} handleDeleteEdgeGroup={mut.handleDeleteEdgeGroup}
            onReassignEdgeSlot={mut.handleReassignEdgeSlot}
            onStartTouchPortLink={(locationId, slot) => {
              const srcLoc = proj.locationMap.get(locationId);
              if (!srcLoc) return;
              const srcPt = proj.fullMapCoords[locationId] ?? { x: 0, y: 0 };
              const angle = COMPASS_ANGLES[slot];
              setEmptyCanvasModal({
                sourceKind: "location",
                sourceId: locationId,
                sourceName: srcLoc.name,
                sourceSlot: slot,
                dropX: Math.round(srcPt.x + Math.cos(angle) * 140),
                dropY: Math.round(srcPt.y + Math.sin(angle) * 140),
                canCreateContainer: mut.canAddContainerHere,
                availableDepths: mut.availableContainerDepthsHere,
                defaultDistanceMeters: srcLoc.container_id
                  ? DEFAULT_INTERIOR_DISTANCE_METERS
                  : DEFAULT_FALLBACK_DISTANCE_METERS,
              });
            }}
            drillIntoContainer={vp.drillIntoContainer}
            onJumpToContainer={vp.handleJumpToContainer} handleCenter={vp.handleCenter}
            isMobileViewport={vp.isMobileViewport} undoCount={undoStack.length} onUndo={handleUndo}
            validationMessage={proj.paletteValidationMessage}
            unreachableCount={proj.reachabilityReport.unreachableIds.length} onFocusInvalid={vp.handleFocusInvalid}
            canAddContainerHere={mut.canAddContainerHere} onQuickAdd={actions.handleQuickAddElement}
            isAutoLayoutPreviewing={isPreviewingAutoLayout} onApplyAutoLayout={actions.handleApplyAutoLayoutPreview}
            onResetAutoLayout={actions.handleResetAutoLayoutPreview} consistencyReport={proj.consistencyReport}
            parties={props.parties ?? EMPTY_PARTIES}
            characterStates={props.characterStates ?? EMPTY_CHAR_STATES}
            characterRecords={props.characterRecords ?? EMPTY_CHAR_RECORDS}
            projectedPresence={proj.projectedPresence}
            externalFocusHighlight={externalFocusHighlight}
            reconcilePreview={reconcilePreview}
            onApplyReconcilePreview={actions.handleApplyReconcilePreview} onCancelReconcilePreview={actions.handleCancelReconcilePreview}
            spatialAccessContext={props.spatialAccessContext}
          />

          <TopologyDialogsHost
            {...sharedGraph}
            revealedEdgeIds={revealedEdgeIds} currentContainerId={currentContainerId}
            canInspectConsistency={canInspectConsistency} worldContext={worldContext}
            workingLocations={workingLocations} workingContainers={workingContainers}
            containerMap={proj.containerMap} fullMapCoords={proj.fullMapCoords} ghostCoords={proj.ghostCoords}
            contextMenu={contextMenu} setContextMenu={setContextMenu}
            emptyCanvasModal={emptyCanvasModal} setEmptyCanvasModal={setEmptyCanvasModal}
            groupModal={groupModal} setGroupModal={setGroupModal}
            standaloneContainerModal={standaloneContainerModal}
            setStandaloneContainerModal={setStandaloneContainerModal}
            promotionPrompt={promotionPrompt} setPromotionPrompt={setPromotionPrompt}
            iconBrowserTarget={iconBrowserTarget} setIconBrowserTarget={setIconBrowserTarget}
            usedMapIconKeys={usedMapIconKeys} setSelectedEdgeState={setSelectedEdgeState}
            setSelectedContainerId={handleUserSelectContainerId}
            setSelectedGhostLocId={handleUserSelectGhostLocId}
            setSelectedLocId={handleUserSelectLocId} setInlineEdgeEdit={setInlineEdgeEdit}
            canDeleteContainer={mut.canDeleteContainer} canDeleteLocation={mut.canDeleteLocation}
            canConvertLocation={mut.canConvertLocation} canMoveOutToParent={mut.canMoveOutToParent}
            drillIntoContainer={vp.drillIntoContainer} handleSetStartingLocation={mut.handleSetStartingLocation}
            handleConvertLocationToContainer={mut.handleConvertLocationToContainer}
            executeImmediateContainerMove={mut.executeImmediateContainerMove}
            handleDeleteLocation={mut.handleDeleteLocation} handleDeleteContainer={mut.handleDeleteContainer}
            openEdgeInDrawer={actions.openEdgeInDrawer} handleToggleEdgeBlocked={mut.handleToggleEdgeBlocked}
            handleToggleEdgeSecret={mut.handleToggleEdgeSecret} handleDeleteEdge={mut.handleDeleteEdge}
            handleDeleteEdgeGroup={mut.handleDeleteEdgeGroup} patchLocation={mut.patchLocation}
            patchContainer={mut.patchContainer}
            handleConfirmEmptyCanvasCreate={mut.handleConfirmEmptyCanvasCreate}
            handleLinkExistingFromEmptyCanvas={mut.handleLinkExistingFromEmptyCanvas}
            handleConfirmGroupIntoContainer={mut.handleConfirmGroupIntoContainer}
            handleConfirmStandaloneContainerCreate={mut.handleConfirmStandaloneContainerCreate}
            handleConfirmPortalPrompt={mut.handleConfirmPortalPrompt}
          />
        </div>

        <TopologyDetailsRegion
          {...sharedGraph}
          isMobileViewport={vp.isMobileViewport} isMobileSheetExpanded={vp.isMobileSheetExpanded}
          setIsMobileSheetExpanded={vp.setIsMobileSheetExpanded} hasDetailsOpen={proj.hasDetailsOpen}
          selectedLocation={proj.selectedLocation} selectedContainer={proj.selectedContainer}
          selectedGhost={proj.selectedGhost} selectedGhostEdges={proj.selectedGhostEdges}
          selectedEdgePair={proj.selectedEdgePair} selectedEdgeBundle={proj.selectedEdgeBundle}
          selectedEdgeState={selectedEdgeState} selectedGhostLocId={selectedGhostLocId}
          currentGhostOverrides={proj.currentGhostOverrides} workingContainers={workingContainers}
          workingLocations={workingLocations} activeLoc={proj.activeLoc}
          baselineSecretEdgeIds={baselineSecretEdgeIds} baselineLocationIds={baselineLocationIds}
          baselineContainerIds={baselineContainerIds} revealedEdgeIds={revealedEdgeIds}
          revealedLoreIds={props.revealedLoreIds ?? EMPTY_STRINGS}
          revealedPropIds={props.revealedPropIds ?? EMPTY_STRINGS}
          worldArtifactLore={props.worldArtifactLore ?? EMPTY_LORE}
          propTransferTargets={props.propTransferTargets} usedMapIconKeys={usedMapIconKeys}
          worldMedia={props.worldMedia ?? EMPTY_MEDIA}
          defaultStartingCharsByLocationId={props.defaultStartingCharsByLocationId}
          visitedContainerIds={props.visitedContainerIds ?? (EMPTY_STRINGS as string[])}
          parties={props.parties ?? EMPTY_PARTIES}
          characterStates={props.characterStates ?? EMPTY_CHAR_STATES}
          characterRecords={props.characterRecords ?? EMPTY_CHAR_RECORDS}
          worldTimestamp={props.worldTimestamp ?? null} worldContext={worldContext}
          effectiveMutatingLocked={effectiveMutatingLocked}
          coLocatedPartyNpcs={props.coLocatedPartyNpcs ?? EMPTY_NPCS}
          isOverriding={Boolean(props.isOverriding)} consistencyReport={proj.consistencyReport}
          clearAllSelection={clearAllSelection} patchLocation={mut.patchLocation}
          patchContainer={mut.patchContainer} handlePatchEdgePair={mut.handlePatchEdgePair}
          resetCoordinates={mut.resetCoordinates} handleResetGhostCoords={vp.handleResetGhostCoords}
          handleDeleteEdge={mut.handleDeleteEdge} canDeleteEdge={mut.canDeleteEdge}
          selectEdgePair={selectEdgePair} selectEdgeBundle={selectEdgeBundle}
          onToggleEdgeReveal={props.onToggleEdgeReveal}
          handleJumpToContainer={vp.handleJumpToContainer} drillIntoContainer={vp.drillIntoContainer}
          onOverrideLocation={props.onOverrideLocation}
          onSaveCampaignLocationLore={props.onSaveCampaignLocationLore}
          onSaveCampaignContainerLore={props.onSaveCampaignContainerLore}
          onToggleLoreReveal={props.onToggleLoreReveal}
          onSaveCampaignLocationProps={props.onSaveCampaignLocationProps}
          onTogglePropReveal={props.onTogglePropReveal} onTransferProp={props.onTransferProp}
          setIconBrowserTarget={setIconBrowserTarget} canDeleteLocation={mut.canDeleteLocation}
          canDeleteContainer={mut.canDeleteContainer} canConvertLocation={mut.canConvertLocation}
          canMoveOutToParent={mut.canMoveOutToParent} handleDeleteLocation={mut.handleDeleteLocation}
          handleDeleteContainer={mut.handleDeleteContainer} onChangeContainerDepth={mut.handleChangeContainerDepth}
          handleSetStartingLocation={mut.handleSetStartingLocation}
          handleConvertLocationToContainer={mut.handleConvertLocationToContainer}
          handleMoveOutToParent={actions.handleMoveOutToParent}
          onOpenMechanicsHelp={props.onOpenMechanicsHelp}
          mapPresence={proj.mapPresence} projectedPresence={proj.projectedPresence}
          spatialAccessContext={props.spatialAccessContext} mapMove={props.mapMove}
        />
      </div>
    </div>
  );
};
