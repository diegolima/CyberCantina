import type React from "react";
import { useEffect, useMemo } from "react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
  PartyRecord,
} from "../../../types";
import {
  computeVisibleMapPresence,
  projectFullMapPresence,
} from "../../../utils/mapPresence";
import { CONTAINER_CARD_HALF_H, CONTAINER_CARD_HALF_W } from "../mapGeometry";
import {
  computeUnreachableLocationIds,
  validateContainersState,
} from "../mapValidation";
import {
  analyzeSpatialConsistency,
  analyzeWorldConsistencySummary,
  type ReconciliationAdjustment,
} from "../spatialConsistency";
import {
  computeFullMapCoords,
  computeGhostNodeCoords,
  projectTopologyForDepth,
  resolveBundleLinkPairs,
  resolveLinkPairForInspector,
  type LinkPairInspectorData,
  type NodeDragState,
  type SelectedEdgeState,
} from "../topologyProjection";

export interface AutoLayoutPreviewState {
  containerId: string | null;
  coords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  priorPan: { x: number; y: number };
  priorZoom: number;
}

export interface ReconcilePreviewState {
  containerId: string | null;
  adjustments: ReconciliationAdjustment[];
  byEdgeId: Record<string, ReconciliationAdjustment>;
}

export interface PendingSaveSelectionSnapshot {
  selectedLoc: { name: string; container_id: string | null } | null;
  selectedCont: {
    name: string;
    parent_container_id: string | null;
    depth: number;
  } | null;
  currentCont: {
    name: string;
    parent_container_id: string | null;
    depth: number;
  } | null;
}

export interface UseTopologyViewProjectionsParams {
  mode: "campaign" | "editor";
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  propLocations: LocationNode[];
  propEdges: LocationEdge[];
  activeLocationId: string;
  presentCharacterLocations?: Record<string, string>;
  currentContainerId: string | null;
  selectedLocId: string | null;
  selectedContainerId: string | null;
  selectedGhostLocId: string | null;
  setSelectedGhostLocId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedEdgeState: SelectedEdgeState | null;
  autoLayoutPreview: AutoLayoutPreviewState | null;
  nodeDrag: NodeDragState | null;
  canInspectConsistency: boolean;
  unlockLore: boolean;
  revealedEdgeIds: readonly string[];
  parties?: readonly PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
}

export function useTopologyViewProjections({
  mode,
  workingContainers,
  workingLocations,
  workingEdges,
  propLocations,
  propEdges,
  activeLocationId,
  presentCharacterLocations,
  currentContainerId,
  selectedLocId,
  selectedContainerId,
  selectedGhostLocId,
  setSelectedGhostLocId,
  selectedEdgeState,
  autoLayoutPreview,
  nodeDrag,
  canInspectConsistency,
  unlockLore,
  revealedEdgeIds,
  parties = [],
  characterStates = {},
  characterRecords = {},
}: UseTopologyViewProjectionsParams) {
  const activeLoc = useMemo(
    () =>
      workingLocations.find((l) => l.id === activeLocationId) ??
      workingLocations.find((l) => l.is_starting_location) ??
      workingLocations[0],
    [workingLocations, activeLocationId]
  );

  const selectedLocation = useMemo(
    () =>
      !selectedContainerId &&
      !selectedGhostLocId &&
      !selectedEdgeState &&
      selectedLocId
        ? workingLocations.find((l) => l.id === selectedLocId) ?? null
        : null,
    [
      workingLocations,
      selectedLocId,
      selectedContainerId,
      selectedGhostLocId,
      selectedEdgeState,
    ]
  );

  const selectedEdgePair = useMemo<LinkPairInspectorData | null>(() => {
    if (selectedEdgeState?.kind !== "pair") return null;
    return resolveLinkPairForInspector(selectedEdgeState.edgeId, workingEdges);
  }, [selectedEdgeState, workingEdges]);

  const selectedEdgeBundle = useMemo<LinkPairInspectorData[] | null>(() => {
    if (selectedEdgeState?.kind !== "bundle") return null;
    const pairs = resolveBundleLinkPairs(selectedEdgeState.edgeIds, workingEdges);
    return pairs.length > 0 ? pairs : null;
  }, [selectedEdgeState, workingEdges]);

  const containerMap = useMemo(
    () => new Map(workingContainers.map((c) => [c.id, c])),
    [workingContainers]
  );
  const locationMap = useMemo(
    () => new Map(workingLocations.map((l) => [l.id, l])),
    [workingLocations]
  );

  const selectedContainer = useMemo(
    () =>
      selectedContainerId ? containerMap.get(selectedContainerId) ?? null : null,
    [selectedContainerId, containerMap]
  );

  const projectedTopology = useMemo(
    () =>
      projectTopologyForDepth(
        currentContainerId,
        workingContainers,
        workingLocations,
        workingEdges,
        activeLoc?.id,
        presentCharacterLocations,
        { mode, unlockLore, revealedEdgeIds }
      ),
    [
      currentContainerId,
      workingContainers,
      workingLocations,
      workingEdges,
      activeLoc?.id,
      presentCharacterLocations,
      mode,
      unlockLore,
      revealedEdgeIds,
    ]
  );

  useEffect(() => {
    if (
      selectedGhostLocId &&
      !projectedTopology.ghostExternalNodes.some(
        (g) => g.destination.id === selectedGhostLocId
      )
    ) {
      setSelectedGhostLocId(null);
    }
  }, [projectedTopology.ghostExternalNodes, selectedGhostLocId, setSelectedGhostLocId]);

  const selectedGhost = useMemo(
    () =>
      selectedGhostLocId
        ? projectedTopology.ghostExternalNodes.find(
            (g) => g.destination.id === selectedGhostLocId
          ) ?? null
        : null,
    [selectedGhostLocId, projectedTopology.ghostExternalNodes]
  );

  const selectedGhostEdges = useMemo(
    () =>
      selectedGhostLocId
        ? projectedTopology.ghostEdges.filter(
            (ge) => ge.externalLocationId === selectedGhostLocId
          )
        : [],
    [selectedGhostLocId, projectedTopology.ghostEdges]
  );

  // Global validation reports (Reachability + Container invariants).
  // In Campaign Player Mode, undiscovered secret links are omitted from visible_edges,
  // so pre-existing locations linked only via hidden secrets are excluded here;
  // backend campaign_map_update enforces reachability after restoring omitted secrets.
  const initialHiddenLinkedLocIds = useMemo(() => {
    if (mode !== "campaign" || unlockLore) return new Set<string>();
    const initialReport = computeUnreachableLocationIds(propLocations, propEdges);
    return new Set(
      initialReport.unreachableIds.filter((id) => !id.startsWith("new_"))
    );
  }, [mode, unlockLore, propLocations, propEdges]);

  const rawReachabilityReport = useMemo(
    () => computeUnreachableLocationIds(workingLocations, workingEdges),
    [workingLocations, workingEdges]
  );
  const reachabilityReport = useMemo(() => {
    if (initialHiddenLinkedLocIds.size === 0) return rawReachabilityReport;
    return {
      ...rawReachabilityReport,
      unreachableIds: rawReachabilityReport.unreachableIds.filter(
        (id) => !initialHiddenLinkedLocIds.has(id)
      ),
    };
  }, [rawReachabilityReport, initialHiddenLinkedLocIds]);
  const unreachableSet = useMemo(
    () => new Set(reachabilityReport.unreachableIds),
    [reachabilityReport.unreachableIds]
  );
  const containerValidationErrors = useMemo(
    () => validateContainersState(workingContainers, workingLocations),
    [workingContainers, workingLocations]
  );
  const hasBlockingErrors =
    Boolean(reachabilityReport.starterError) ||
    reachabilityReport.unreachableIds.length > 0 ||
    containerValidationErrors.length > 0;

  const consistencyReport = useMemo(() => {
    if (!canInspectConsistency) {
      return {
        scopeContainerId: currentContainerId,
        diagnostics: [],
        diagnosticsByEdgeId: {},
        anchorResolutions: {},
        proposedAdjustments: [],
        proposedByEdgeId: {},
        errorCount: 0,
        warningCount: 0,
        infoCount: 0,
      };
    }
    return analyzeSpatialConsistency({
      scopeContainerId: currentContainerId,
      containers: workingContainers,
      locations: workingLocations,
      edges: workingEdges,
      options: { mode, unlockLore, revealedEdgeIds },
    });
  }, [
    canInspectConsistency,
    currentContainerId,
    workingContainers,
    workingLocations,
    workingEdges,
    mode,
    unlockLore,
    revealedEdgeIds,
  ]);

  const worldConsistencySummary = useMemo(() => {
    if (!canInspectConsistency) {
      return {
        totalErrors: 0,
        totalWarnings: 0,
        totalInfos: 0,
        byScope: [],
        allDiagnostics: [],
        allProposedAdjustments: [],
      };
    }
    return analyzeWorldConsistencySummary({
      containers: workingContainers,
      locations: workingLocations,
      edges: workingEdges,
      options: { mode, unlockLore, revealedEdgeIds },
    });
  }, [
    canInspectConsistency,
    workingContainers,
    workingLocations,
    workingEdges,
    mode,
    unlockLore,
    revealedEdgeIds,
  ]);

  const settledFullMapCoords = useMemo(() => {
    const pseudoNodes: LocationNode[] = [
      ...projectedTopology.visibleLocations,
      ...projectedTopology.visibleSupernodes.map((sn) => ({
        id: sn.container.id,
        world_id: sn.container.world_id,
        name: sn.container.name,
        summary: sn.container.description,
        description: sn.container.description,
        environmental_tags: sn.container.environmental_tags,
        is_starting_location: false,
        ui_x: sn.container.ui_x ?? null,
        ui_y: sn.container.ui_y ?? null,
      })),
    ];
    const pseudoEdges: LocationEdge[] = projectedTopology.projectedEdges.map(
      (pe) => ({
        ...pe.rawEdge,
        id: pe.id,
        from_location_id: pe.sourceNodeId,
        to_location_id: pe.targetNodeId,
      })
    );
    return computeFullMapCoords(
      pseudoNodes,
      pseudoEdges,
      projectedTopology.anchorNodeId
    );
  }, [projectedTopology]);

  const fullMapCoords = useMemo(() => {
    if (autoLayoutPreview) {
      return autoLayoutPreview.coords;
    }
    if (nodeDrag && nodeDrag.hasMoved && nodeDrag.kind !== "ghost") {
      return {
        ...settledFullMapCoords,
        [nodeDrag.id]: { x: nodeDrag.currX, y: nodeDrag.currY },
      };
    }
    return settledFullMapCoords;
  }, [autoLayoutPreview, settledFullMapCoords, nodeDrag]);

  const visibleFootprints = useMemo(() => {
    const map: Record<string, { halfW: number; halfH: number }> = {};
    for (const loc of projectedTopology.visibleLocations) {
      map[loc.id] = { halfW: 54, halfH: 34 };
    }
    for (const sn of projectedTopology.visibleSupernodes) {
      map[sn.container.id] = {
        halfW: CONTAINER_CARD_HALF_W + 6,
        halfH: CONTAINER_CARD_HALF_H + 8,
      };
    }
    return map;
  }, [projectedTopology.visibleLocations, projectedTopology.visibleSupernodes]);

  const currentScopeContainer = currentContainerId
    ? containerMap.get(currentContainerId) ?? null
    : null;
  const currentGhostOverrides = currentScopeContainer?.ghost_coords;

  const settledGhostCoords = useMemo(() => {
    if (autoLayoutPreview) {
      return autoLayoutPreview.ghostCoords;
    }
    return computeGhostNodeCoords(
      projectedTopology.ghostExternalNodes,
      projectedTopology.ghostEdges,
      settledFullMapCoords,
      currentGhostOverrides,
      visibleFootprints
    );
  }, [
    autoLayoutPreview,
    projectedTopology.ghostExternalNodes,
    projectedTopology.ghostEdges,
    settledFullMapCoords,
    currentGhostOverrides,
    visibleFootprints,
  ]);

  const ghostCoords = useMemo(() => {
    if (nodeDrag && nodeDrag.hasMoved && nodeDrag.kind === "ghost") {
      return {
        ...settledGhostCoords,
        [nodeDrag.id]: { x: nodeDrag.currX, y: nodeDrag.currY },
      };
    }
    return settledGhostCoords;
  }, [settledGhostCoords, nodeDrag]);

  const activeNeighborIds = useMemo(() => {
    if (!activeLoc) return new Set<string>();
    return new Set(
      workingEdges
        .filter((e) => e.from_location_id === activeLoc.id)
        .map((e) => e.to_location_id)
    );
  }, [workingEdges, activeLoc]);

  // Map outgoing occupied compass slots per L0 location ID
  const occupiedSlotsByLocId = useMemo(() => {
    const map = new Map<string, Set<CompassDirection>>();
    for (const e of workingEdges) {
      if (!e.compass_direction) continue;
      if (!map.has(e.from_location_id)) map.set(e.from_location_id, new Set());
      map.get(e.from_location_id)!.add(e.compass_direction);
    }
    return map;
  }, [workingEdges]);

  const hasDetailsOpen = Boolean(
    selectedLocation ||
      selectedContainer ||
      selectedGhost ||
      selectedEdgePair ||
      (selectedEdgeBundle && selectedEdgeBundle.length > 0)
  );

  const paletteValidationMessage =
    reachabilityReport.starterError || containerValidationErrors[0] || null;

  const validationSummary =
    reachabilityReport.starterError ||
    containerValidationErrors[0] ||
    (reachabilityReport.unreachableIds.length > 0
      ? `${reachabilityReport.unreachableIds.length} unlinked location(s) cannot reach/return from Starting Location`
      : null);

  const mapPresence = useMemo(
    () =>
      computeVisibleMapPresence({
        locations: workingLocations,
        edges: workingEdges,
        parties,
        characterStates,
        characterRecords,
        activeLocationId: activeLoc?.id ?? activeLocationId,
        unlockLore: mode === "editor" ? true : unlockLore,
        revealedEdgeIds,
      }),
    [
      workingLocations,
      workingEdges,
      parties,
      characterStates,
      characterRecords,
      activeLoc?.id,
      activeLocationId,
      mode,
      unlockLore,
      revealedEdgeIds,
    ]
  );

  const projectedPresence = useMemo(() => {
    const visibleLocationIds = new Set(
      projectedTopology.visibleLocations.map((l) => l.id)
    );
    const ghostLocationIds = new Set(
      projectedTopology.ghostExternalNodes.map((g) => g.destination.id)
    );
    const locVisibleNodeId = projectedTopology.locationVisibleNodeId ?? {};
    const locIdsByContainer = new Map<string, string[]>();
    for (const [locId, visNodeId] of Object.entries(locVisibleNodeId)) {
      if (visNodeId === locId) continue;
      const list = locIdsByContainer.get(visNodeId);
      if (list) list.push(locId);
      else locIdsByContainer.set(visNodeId, [locId]);
    }
    const supernodes = projectedTopology.visibleSupernodes.map((sn) => ({
      containerId: sn.container.id,
      descendantLocationIds: locIdsByContainer.get(sn.container.id) ?? [],
    }));
    const locationNameById = new Map(
      workingLocations.map((l) => [l.id, l.name])
    );
    return projectFullMapPresence(mapPresence, {
      visibleLocationIds,
      ghostLocationIds,
      supernodes,
      locationVisibleNodeId: locVisibleNodeId,
      locationNameById,
    });
  }, [mapPresence, projectedTopology, workingLocations]);

  return {
    activeLoc,
    selectedLocation,
    selectedEdgePair,
    selectedEdgeBundle,
    containerMap,
    locationMap,
    selectedContainer,
    projectedTopology,
    mapPresence,
    projectedPresence,
    selectedGhost,
    selectedGhostEdges,
    reachabilityReport,
    unreachableSet,
    hasBlockingErrors,
    consistencyReport,
    worldConsistencySummary,
    fullMapCoords,
    visibleFootprints,
    currentGhostOverrides,
    ghostCoords,
    activeNeighborIds,
    occupiedSlotsByLocId,
    hasDetailsOpen,
    paletteValidationMessage,
    validationSummary,
  };
}
