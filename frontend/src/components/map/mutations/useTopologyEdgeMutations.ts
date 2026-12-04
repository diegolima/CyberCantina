import type React from "react";
import { useCallback } from "react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import type { ReconciliationAdjustment } from "../spatialConsistency";
import {
  applyAdjustmentsToEdges,
  applyEdgePairPatchToEdges,
  canDeleteEdgePure,
  reassignEdgeCompassSlot,
  type EdgePairPatch,
} from "./edgeSnapshotOps";
import { filterEdgesAfterDeletion, type GraphSnapshot } from "../topologyProjection";

export interface UseTopologyEdgeMutationsParams {
  mode: "editor" | "campaign";
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  isMutatingLocked: boolean;
  commitNextGraph: (next: GraphSnapshot, pushUndo?: boolean) => void;
  commitGraphWithConsistencyAutoSync: (
    next: GraphSnapshot,
    pushUndo?: boolean,
    changedEdgeIds?: readonly string[]
  ) => number;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  onEdgesRemoved?: (removedIds: Set<string>) => void;
}

export function useTopologyEdgeMutations({
  mode,
  workingContainers,
  workingLocations,
  workingEdges,
  isMutatingLocked,
  commitNextGraph,
  commitGraphWithConsistencyAutoSync,
  setStatusNotice,
  onEdgesRemoved,
}: UseTopologyEdgeMutationsParams) {
  const handlePatchEdgePair = useCallback(
    (edgeId: string, patch: EdgePairPatch) => {
      if (isMutatingLocked) return;
      const { nextEdges, changed, affectsConsistency, conflictNotice } =
        applyEdgePairPatchToEdges(workingEdges, edgeId, patch);
      if (conflictNotice) {
        setStatusNotice(conflictNotice);
      }
      if (!changed) return;
      if (affectsConsistency) {
        commitGraphWithConsistencyAutoSync(
          {
            containers: workingContainers,
            locations: workingLocations,
            edges: nextEdges,
          },
          true,
          [edgeId]
        );
      } else {
        commitNextGraph({
          containers: workingContainers,
          locations: workingLocations,
          edges: nextEdges,
        });
      }
    },
    [
      isMutatingLocked,
      workingEdges,
      workingContainers,
      workingLocations,
      commitNextGraph,
      commitGraphWithConsistencyAutoSync,
      setStatusNotice,
    ]
  );

  const handleUpdateEdgeDistance = useCallback(
    (edgeId: string, distanceMeters: number) => {
      handlePatchEdgePair(edgeId, { distance_meters: distanceMeters });
    },
    [handlePatchEdgePair]
  );

  const handleToggleEdgeBlocked = useCallback(
    (edgeId: string) => {
      const target = workingEdges.find((e) => e.id === edgeId);
      if (!target) return;
      handlePatchEdgePair(edgeId, { is_blocked: !target.is_blocked });
    },
    [workingEdges, handlePatchEdgePair]
  );

  const handleToggleEdgeSecret = useCallback(
    (edgeId: string) => {
      const target = workingEdges.find((e) => e.id === edgeId);
      if (!target) return;
      handlePatchEdgePair(edgeId, { is_secret: !target.is_secret });
    },
    [workingEdges, handlePatchEdgePair]
  );

  const handleUpdateEdgeLabel = useCallback(
    (edgeId: string, label: string) => {
      handlePatchEdgePair(edgeId, { direction_label: label });
    },
    [handlePatchEdgePair]
  );

  const handleReassignEdgeSlot = useCallback(
    (edgeId: string, nextSlot: CompassDirection) => {
      if (isMutatingLocked) return;
      const res = reassignEdgeCompassSlot(workingEdges, edgeId, nextSlot);
      if (!res.changed) {
        if (res.reason) setStatusNotice(res.reason);
        return;
      }
      commitGraphWithConsistencyAutoSync(
        {
          containers: workingContainers,
          locations: workingLocations,
          edges: res.edges,
        },
        true,
        [edgeId]
      );
      setStatusNotice(`Moved link port to ${nextSlot} (Undo to revert).`);
    },
    [
      isMutatingLocked,
      workingEdges,
      workingContainers,
      workingLocations,
      commitGraphWithConsistencyAutoSync,
      setStatusNotice,
    ]
  );

  const applyReconciliationAdjustments = useCallback(
    (adjustments: readonly ReconciliationAdjustment[]) => {
      if (isMutatingLocked || adjustments.length === 0) return;
      const { edges: nextEdges, adjustedPairs } = applyAdjustmentsToEdges(
        workingEdges,
        adjustments
      );
      if (adjustedPairs === 0) {
        setStatusNotice("Links are already within tolerance.");
        return;
      }
      commitNextGraph(
        {
          containers: workingContainers,
          locations: workingLocations,
          edges: nextEdges,
        },
        true
      );
      setStatusNotice(
        `Applied ${adjustedPairs} consistent distance adjustment${adjustedPairs === 1 ? "" : "s"} — Undo to revert.`
      );
    },
    [
      isMutatingLocked,
      workingEdges,
      workingContainers,
      workingLocations,
      commitNextGraph,
      setStatusNotice,
    ]
  );

  const canDeleteEdge = useCallback(
    (edgeId: string) => canDeleteEdgePure(mode, workingEdges, edgeId),
    [mode, workingEdges]
  );

  const deleteEdgeIds = useCallback(
    (edgeIds: string[]) => {
      const nextEdges = filterEdgesAfterDeletion(workingEdges, edgeIds);
      if (nextEdges === workingEdges) return;
      commitNextGraph({
        containers: workingContainers,
        locations: workingLocations,
        edges: nextEdges,
      });
      const removedIds = new Set(
        workingEdges
          .filter((e) => !nextEdges.includes(e))
          .map((e) => e.id)
      );
      onEdgesRemoved?.(removedIds);
    },
    [workingEdges, workingContainers, workingLocations, commitNextGraph, onEdgesRemoved]
  );

  const handleDeleteEdge = useCallback(
    (edgeId: string) => {
      deleteEdgeIds([edgeId]);
    },
    [deleteEdgeIds]
  );

  const handleDeleteEdgeGroup = useCallback(
    (edgeIds: string[]) => {
      deleteEdgeIds(edgeIds);
    },
    [deleteEdgeIds]
  );

  return {
    handlePatchEdgePair,
    handleReassignEdgeSlot,
    handleUpdateEdgeDistance,
    handleUpdateEdgeLabel,
    handleToggleEdgeBlocked,
    handleToggleEdgeSecret,
    handleDeleteEdge,
    handleDeleteEdgeGroup,
    canDeleteEdge,
    applyReconciliationAdjustments,
  };
}
