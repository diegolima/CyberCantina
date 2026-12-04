import React, { useCallback } from "react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../types";
import { computeReconciliationPlan } from "./spatialConsistency";
import type {
  EmptyCanvasLinkState,
  GroupIntoContainerState,
  PassageHubCollisionState,
  StandaloneContainerCreateState,
} from "./MapDialogs";
import { applyAdjustmentsToEdges } from "./mutations/edgeSnapshotOps";
import { sanitizeSnapshotAnchors } from "./topologySnapshotOps";
import { useTopologyConnectionMutations } from "./mutations/useTopologyConnectionMutations";
import { useTopologyEntityMutations } from "./mutations/useTopologyEntityMutations";
import { useTopologyEdgeMutations } from "./mutations/useTopologyEdgeMutations";
import type {
  GraphSnapshot,
  ProjectedDepthTopology,
  PromotionPromptState,
} from "./topologyProjection";

export {
  applyAdjustmentsToEdges,
  buildBidirectionalEdgePair,
  reassignEdgeCompassSlot,
  resolveDefaultNewEdgeDistance,
  resolveNodeConnectionEndpoint,
  sanitizeSnapshotAnchors,
  type EdgePairPatch,
} from "./topologySnapshotOps";

export interface UseTopologyMutationsParams {
  worldId: string;
  mode: "editor" | "campaign";
  propContainers: LocationContainer[];
  propLocations: LocationNode[];
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  baselineContainerIds: Set<string>;
  currentContainerId: string | null;
  containerMap: Map<string, LocationContainer>;
  locationMap: Map<string, LocationNode>;
  occupiedSlotsByLocId: Map<string, Set<CompassDirection>>;
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  selectedLocId: string | null;
  selectedContainerId: string | null;
  isMutatingLocked: boolean;
  commitNextGraph: (next: GraphSnapshot, pushUndo?: boolean) => void;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  hubCollisionModal: PassageHubCollisionState | null;
  setHubCollisionModal: React.Dispatch<
    React.SetStateAction<PassageHubCollisionState | null>
  >;
  emptyCanvasModal: EmptyCanvasLinkState | null;
  setEmptyCanvasModal: React.Dispatch<
    React.SetStateAction<EmptyCanvasLinkState | null>
  >;
  groupModal: GroupIntoContainerState | null;
  setGroupModal: React.Dispatch<
    React.SetStateAction<GroupIntoContainerState | null>
  >;
  standaloneContainerModal: StandaloneContainerCreateState | null;
  setStandaloneContainerModal: React.Dispatch<
    React.SetStateAction<StandaloneContainerCreateState | null>
  >;
  onEdgesRemoved?: (removedIds: Set<string>) => void;
  setPromotionPrompt: React.Dispatch<
    React.SetStateAction<PromotionPromptState | null>
  >;
  autoSyncConsistency?: boolean;
  unlockLore?: boolean;
  revealedEdgeIds?: readonly string[];
}

export function useTopologyMutations({
  worldId,
  mode,
  propContainers,
  propLocations,
  workingContainers,
  workingLocations,
  workingEdges,
  baselineContainerIds,
  currentContainerId,
  containerMap,
  locationMap,
  occupiedSlotsByLocId,
  projectedTopology,
  fullMapCoords,
  selectedLocId,
  selectedContainerId,
  isMutatingLocked,
  commitNextGraph,
  setSelectedContainerId,
  setSelectedLocId,
  setStatusNotice,
  hubCollisionModal,
  setHubCollisionModal,
  emptyCanvasModal,
  setEmptyCanvasModal,
  groupModal,
  setGroupModal,
  standaloneContainerModal,
  setStandaloneContainerModal,
  onEdgesRemoved,
  setPromotionPrompt,
  autoSyncConsistency = false,
  unlockLore = false,
  revealedEdgeIds = [],
}: UseTopologyMutationsParams) {
  const commitGraphWithConsistencyAutoSync = useCallback(
    (
      next: GraphSnapshot,
      pushUndo = true,
      changedEdgeIds: readonly string[] = []
    ) => {
      const cleanedLocs = sanitizeSnapshotAnchors(next.containers, next.locations);
      const sanitized: GraphSnapshot =
        cleanedLocs === next.locations ? next : { ...next, locations: cleanedLocs };

      if (!autoSyncConsistency) {
        commitNextGraph(sanitized, pushUndo);
        return 0;
      }
      const plan = computeReconciliationPlan({
        scopeContainerId: currentContainerId,
        containers: sanitized.containers,
        locations: sanitized.locations,
        edges: sanitized.edges,
        options: {
          mode,
          unlockLore,
          revealedEdgeIds,
          changedEdgeIds,
        },
      });
      if (plan.length === 0) {
        commitNextGraph(sanitized, pushUndo);
        return 0;
      }
      const { edges: syncedEdges, adjustedPairs } = applyAdjustmentsToEdges(
        sanitized.edges,
        plan
      );
      commitNextGraph(
        adjustedPairs > 0 ? { ...sanitized, edges: syncedEdges } : sanitized,
        pushUndo
      );
      if (adjustedPairs > 0) {
        setStatusNotice(
          `Auto-synced ${adjustedPairs} unlocked link${adjustedPairs === 1 ? "" : "s"} — Undo to revert.`
        );
      }
      return adjustedPairs;
    },
    [
      autoSyncConsistency,
      commitNextGraph,
      currentContainerId,
      mode,
      unlockLore,
      revealedEdgeIds,
      setStatusNotice,
    ]
  );

  const entityMutations = useTopologyEntityMutations({
    worldId,
    mode,
    propContainers,
    propLocations,
    workingContainers,
    workingLocations,
    workingEdges,
    baselineContainerIds,
    currentContainerId,
    containerMap,
    locationMap,
    fullMapCoords,
    selectedLocId,
    selectedContainerId,
    isMutatingLocked,
    commitNextGraph,
    commitGraphWithConsistencyAutoSync,
    setSelectedContainerId,
    setSelectedLocId,
    setStatusNotice,
    groupModal,
    setGroupModal,
    standaloneContainerModal,
    setStandaloneContainerModal,
  });

  const connectionMutations = useTopologyConnectionMutations({
    worldId,
    mode,
    workingContainers,
    workingLocations,
    workingEdges,
    currentContainerId,
    containerMap,
    locationMap,
    occupiedSlotsByLocId,
    projectedTopology,
    fullMapCoords,
    commitNextGraph,
    setSelectedContainerId,
    setSelectedLocId,
    setStatusNotice,
    hubCollisionModal,
    setHubCollisionModal,
    emptyCanvasModal,
    setEmptyCanvasModal,
    setPromotionPrompt,
    unlockLore,
    revealedEdgeIds,
  });

  const edgeMutations = useTopologyEdgeMutations({
    mode,
    workingContainers,
    workingLocations,
    workingEdges,
    isMutatingLocked,
    commitNextGraph,
    commitGraphWithConsistencyAutoSync,
    setStatusNotice,
    onEdgesRemoved,
  });

  return {
    ...entityMutations,
    ...connectionMutations,
    ...edgeMutations,
  };
}
