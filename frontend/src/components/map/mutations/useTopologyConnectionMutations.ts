import type React from "react";
import { useCallback } from "react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import type {
  EmptyCanvasLinkState,
  PassageHubCollisionState,
} from "../MapDialogs";
import { inferMapIconKey } from "../mapIcons";
import { formatSuggestedDistanceLabel } from "../spatialConsistency";
import {
  buildBidirectionalEdgePair,
  resolveDefaultNewEdgeDistance,
  resolveNodeConnectionEndpoint,
} from "./edgeSnapshotOps";
import { computeHubCollisionSnapshot } from "../topologySnapshotOps";
import {
  clampEdgeDistanceMeters,
  computePromotionCandidates,
  DEFAULT_EXTERIOR_DISTANCE_METERS,
  DEFAULT_FALLBACK_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  makeUniqueId,
  resolveAutoTargetSlot,
  type GraphSnapshot,
  type ProjectedDepthTopology,
  type PromotionPromptState,
} from "../topologyProjection";

export interface UseTopologyConnectionMutationsParams {
  worldId: string;
  mode: "editor" | "campaign";
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  currentContainerId: string | null;
  containerMap: Map<string, LocationContainer>;
  locationMap: Map<string, LocationNode>;
  occupiedSlotsByLocId: Map<string, Set<CompassDirection>>;
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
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
  setPromotionPrompt: React.Dispatch<
    React.SetStateAction<PromotionPromptState | null>
  >;
  unlockLore: boolean;
  revealedEdgeIds: readonly string[];
}

export function useTopologyConnectionMutations({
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
}: UseTopologyConnectionMutationsParams) {
  const executeDirectEdgeCreation = useCallback(
    (
      fromLoc: LocationNode,
      toLoc: LocationNode,
      direction: CompassDirection,
      distanceMeters: number,
      bidirectional: boolean,
      promoteIds: Set<string>,
      overrideLocations?: LocationNode[],
      overrideContainers?: LocationContainer[],
      targetDirection?: CompassDirection
    ) => {
      const baseLocs = overrideLocations ?? workingLocations;
      const baseConts = overrideContainers ?? workingContainers;
      const nextLocs =
        promoteIds.size > 0
          ? baseLocs.map((l) =>
              promoteIds.has(l.id) ? { ...l, is_entry_exit: true } : l
            )
          : baseLocs;

      const newEdges = buildBidirectionalEdgePair({
        worldId,
        fromLoc,
        toLoc,
        direction,
        targetDirection,
        distanceMeters,
        bidirectional,
      });

      commitNextGraph({
        containers: baseConts,
        locations: nextLocs,
        edges: [...workingEdges, ...newEdges],
      });
      setPromotionPrompt(null);
    },
    [
      workingLocations,
      workingContainers,
      workingEdges,
      worldId,
      commitNextGraph,
      setPromotionPrompt,
    ]
  );

  const initiateConnection = useCallback(
    (opts: {
      sourceKind: "location" | "container";
      sourceId: string;
      sourceSlot: CompassDirection;
      targetKind: "location" | "container";
      targetId: string;
      explicitTargetSlot?: CompassDirection;
      distanceMeters?: number;
    }) => {
      const srcInfo = resolveNodeConnectionEndpoint({
        kind: opts.sourceKind,
        id: opts.sourceId,
        locationMap,
        containerMap,
        workingContainers,
        workingLocations,
        dynamicPortalIds: projectedTopology.dynamicPortalIds,
      });
      const tgtInfo = resolveNodeConnectionEndpoint({
        kind: opts.targetKind,
        id: opts.targetId,
        locationMap,
        containerMap,
        workingContainers,
        workingLocations,
        dynamicPortalIds: projectedTopology.dynamicPortalIds,
      });
      if (!srcInfo.loc || !tgtInfo.loc) {
        setStatusNotice(
          "Cannot connect to an empty container — add a location or sub-container inside it first."
        );
        return;
      }
      if (srcInfo.loc.id === tgtInfo.loc.id) return;

      const { distanceMeters, fromGeometry } = resolveDefaultNewEdgeDistance({
        fromLoc: srcInfo.loc,
        toLoc: tgtInfo.loc,
        sourceKind: opts.sourceKind,
        targetKind: opts.targetKind,
        explicitDistanceMeters: opts.distanceMeters,
        sourceCompass: opts.sourceSlot,
        scopeContainerId: currentContainerId,
        containers: workingContainers,
        locations: workingLocations,
        edges: workingEdges,
        options: { mode, unlockLore, revealedEdgeIds },
      });

      const alreadyConnected = workingEdges.some(
        (e) =>
          (e.from_location_id === srcInfo.loc!.id &&
            e.to_location_id === tgtInfo.loc!.id) ||
          (e.from_location_id === tgtInfo.loc!.id &&
            e.to_location_id === srcInfo.loc!.id)
      );
      if (alreadyConnected) {
        setStatusNotice("Those locations are already linked.");
        return;
      }

      const srcPt = fullMapCoords[opts.sourceId] ?? { x: 0, y: 0 };
      const tgtPt = fullMapCoords[opts.targetId] ?? { x: 100, y: 0 };
      const targetOccupiedSet =
        occupiedSlotsByLocId.get(tgtInfo.loc.id) ?? new Set<CompassDirection>();
      const resolvedTarget = resolveAutoTargetSlot(
        opts.sourceSlot,
        targetOccupiedSet,
        opts.explicitTargetSlot
      );

      const srcExistingEdge = workingEdges.find(
        (e) =>
          e.from_location_id === srcInfo.loc!.id &&
          e.compass_direction === opts.sourceSlot
      );
      const isContainerBodyDrop =
        opts.targetKind === "container" && !opts.explicitTargetSlot;
      const candidates = computePromotionCandidates(
        srcInfo.loc,
        tgtInfo.loc,
        containerMap,
        projectedTopology.dynamicPortalIds
      );
      const needsModal =
        isContainerBodyDrop ||
        (tgtInfo.container != null && tgtInfo.candidates.length > 1) ||
        candidates.length > 0;

      const tgtExistingEdge =
        !needsModal && resolvedTarget.collides
          ? workingEdges.find(
              (e) =>
                e.from_location_id === tgtInfo.loc!.id &&
                e.compass_direction === resolvedTarget.slot
            )
          : undefined;

      if (srcExistingEdge || tgtExistingEdge) {
        const collidingSide =
          srcExistingEdge && tgtExistingEdge
            ? "both"
            : tgtExistingEdge
            ? "target"
            : "source";
        const occEdge = srcExistingEdge || tgtExistingEdge!;
        const occOther =
          locationMap.get(occEdge.to_location_id)?.name ?? "another location";
        setHubCollisionModal({
          sourceNodeId: srcInfo.loc.id,
          sourceName: srcInfo.loc.name,
          sourceSlot: opts.sourceSlot,
          targetNodeId: tgtInfo.loc.id,
          targetName: tgtInfo.loc.name,
          targetSlot: resolvedTarget.slot,
          collidingSide,
          occupiedByName: occOther,
          suggestedHubName: `${
            collidingSide === "target" ? tgtInfo.loc.name : srcInfo.loc.name
          } — Junction`,
          distanceMeters,
          x: Math.round((srcPt.x + tgtPt.x) / 2),
          y: Math.round((srcPt.y + tgtPt.y) / 2),
        });
        return;
      }

      if (needsModal) {
        setPromotionPrompt({
          fromLocation: srcInfo.loc,
          toLocation: tgtInfo.loc,
          targetContainerForLocationPick:
            tgtInfo.container && tgtInfo.candidates.length > 1
              ? tgtInfo.container
              : null,
          targetLocationCandidates: tgtInfo.candidates,
          chosenTargetLocationId: tgtInfo.loc.id,
          direction: opts.sourceSlot,
          explicitTargetSlot: opts.explicitTargetSlot,
          distanceMeters,
          bidirectional: true,
          candidates,
        });
        return;
      }

      executeDirectEdgeCreation(
        srcInfo.loc,
        tgtInfo.loc,
        opts.sourceSlot,
        distanceMeters,
        true,
        new Set(),
        undefined,
        undefined,
        resolvedTarget.slot
      );
      if (fromGeometry) {
        setStatusNotice(
          `Linked ${srcInfo.loc.name} ↔ ${tgtInfo.loc.name} (${formatSuggestedDistanceLabel(
            distanceMeters
          )} from map geometry).`
        );
      }
    },
    [
      locationMap,
      workingContainers,
      workingLocations,
      workingEdges,
      projectedTopology.dynamicPortalIds,
      containerMap,
      fullMapCoords,
      occupiedSlotsByLocId,
      executeDirectEdgeCreation,
      setStatusNotice,
      setHubCollisionModal,
      setPromotionPrompt,
      currentContainerId,
      mode,
      unlockLore,
      revealedEdgeIds,
    ]
  );

  const handleConfirmPortalPrompt = useCallback(
    (
      fromLoc: LocationNode,
      toLoc: LocationNode,
      direction: CompassDirection,
      distanceMeters: number,
      bidirectional: boolean,
      promoteIds: Set<string>,
      explicitTargetSlot?: CompassDirection
    ) => {
      const targetOccupiedSet =
        occupiedSlotsByLocId.get(toLoc.id) ?? new Set<CompassDirection>();
      const resolvedTarget = resolveAutoTargetSlot(
        direction,
        targetOccupiedSet,
        explicitTargetSlot
      );
      if (resolvedTarget.collides) {
        const occEdge = workingEdges.find(
          (e) =>
            e.from_location_id === toLoc.id &&
            e.compass_direction === resolvedTarget.slot
        );
        const occOther = occEdge
          ? locationMap.get(occEdge.to_location_id)?.name ?? "another location"
          : "another location";
        const srcPt =
          fullMapCoords[fromLoc.id] ??
          fullMapCoords[fromLoc.container_id ?? ""] ?? { x: 0, y: 0 };
        const tgtPt =
          fullMapCoords[toLoc.id] ??
          fullMapCoords[toLoc.container_id ?? ""] ?? { x: 100, y: 0 };
        setPromotionPrompt(null);
        setHubCollisionModal({
          sourceNodeId: fromLoc.id,
          sourceName: fromLoc.name,
          sourceSlot: direction,
          targetNodeId: toLoc.id,
          targetName: toLoc.name,
          targetSlot: resolvedTarget.slot,
          collidingSide: "target",
          occupiedByName: occOther,
          suggestedHubName: `${toLoc.name} — Junction`,
          distanceMeters,
          x: Math.round((srcPt.x + tgtPt.x) / 2),
          y: Math.round((srcPt.y + tgtPt.y) / 2),
          promoteIds: promoteIds.size > 0 ? Array.from(promoteIds) : undefined,
        });
        return;
      }

      executeDirectEdgeCreation(
        fromLoc,
        toLoc,
        direction,
        distanceMeters,
        bidirectional,
        promoteIds,
        undefined,
        undefined,
        resolvedTarget.slot
      );
    },
    [
      occupiedSlotsByLocId,
      workingEdges,
      locationMap,
      fullMapCoords,
      setPromotionPrompt,
      setHubCollisionModal,
      executeDirectEdgeCreation,
    ]
  );

  const handleConfirmHubCollision = useCallback(
    (hubName: string, distanceMeters: number) => {
      if (!hubCollisionModal) return;
      const st = hubCollisionModal;
      const srcLoc = locationMap.get(st.sourceNodeId);
      const tgtLoc = locationMap.get(st.targetNodeId);
      if (!srcLoc || !tgtLoc) {
        setHubCollisionModal(null);
        return;
      }
      const { snapshot, hubId } = computeHubCollisionSnapshot({
        worldId,
        st,
        hubName,
        distanceMeters,
        srcLoc,
        tgtLoc,
        workingContainers,
        workingLocations,
        workingEdges,
        locationMap,
        fullMapCoords,
        occupiedSlotsByLocId,
      });
      commitNextGraph(snapshot);
      setHubCollisionModal(null);
      setSelectedContainerId(null);
      setSelectedLocId(hubId);
      setStatusNotice(`Created Passage Hub "${hubName}" branching both paths.`);
    },
    [
      hubCollisionModal,
      locationMap,
      worldId,
      workingEdges,
      workingContainers,
      workingLocations,
      fullMapCoords,
      occupiedSlotsByLocId,
      commitNextGraph,
      setHubCollisionModal,
      setSelectedContainerId,
      setSelectedLocId,
      setStatusNotice,
    ]
  );

  const handleConfirmEmptyCanvasCreate = useCallback(
    (opts: {
      kind: "location" | "hub" | "container";
      name: string;
      distanceMeters: number;
      containerDepth?: 1 | 2 | 3 | 4;
    }) => {
      if (!emptyCanvasModal) return;
      const st = emptyCanvasModal;

      const sourceLoc = resolveNodeConnectionEndpoint({
        kind: st.sourceKind,
        id: st.sourceId,
        locationMap,
        containerMap,
        workingContainers,
        workingLocations,
        dynamicPortalIds: projectedTopology.dynamicPortalIds,
      }).loc;
      if (!sourceLoc) {
        setEmptyCanvasModal(null);
        return;
      }

      if (opts.kind === "container") {
        const contId = makeUniqueId("new_cont");
        const portalId = makeUniqueId("new_loc");
        const depth = opts.containerDepth ?? 1;
        const newCont: LocationContainer = {
          id: contId,
          world_id: worldId,
          parent_container_id: currentContainerId,
          depth,
          name: opts.name,
          description: "A newly added structure.",
          environmental_tags: [],
          lore_nodes: [],
          ui_x: Math.round(st.dropX),
          ui_y: Math.round(st.dropY),
          icon: inferMapIconKey({
            kind: "container",
            depth,
            name: opts.name,
          }),
        };
        const portalLoc: LocationNode = {
          id: portalId,
          world_id: worldId,
          container_id: contId,
          is_entry_exit: true,
          name: `${opts.name} Entrance`,
          summary: `Entrance into ${opts.name}.`,
          description: `The gateway leading into ${opts.name}.`,
          environmental_tags: ["entrance"],
          is_starting_location: false,
          is_character_starting_location: false,
          is_hub: false,
          is_visited: false,
          props: [],
          icon: inferMapIconKey({
            kind: "location",
            name: `${opts.name} Entrance`,
            tags: ["entrance"],
          }),
        };
        const updatedSource =
          sourceLoc.container_id && !sourceLoc.is_entry_exit
            ? { ...sourceLoc, is_entry_exit: true }
            : sourceLoc;
        const nextLocs = workingLocations
          .map((l) => (l.id === sourceLoc.id ? updatedSource : l))
          .concat(portalLoc);

        executeDirectEdgeCreation(
          updatedSource,
          portalLoc,
          st.sourceSlot,
          clampEdgeDistanceMeters(opts.distanceMeters, DEFAULT_EXTERIOR_DISTANCE_METERS),
          true,
          new Set(),
          nextLocs,
          [...workingContainers, newCont]
        );
        setSelectedContainerId(contId);
        setSelectedLocId(null);
        setEmptyCanvasModal(null);
        return;
      }

      const isHub = opts.kind === "hub";
      const newLocId = makeUniqueId(isHub ? "new_hub" : "new_loc");
      const newLoc: LocationNode = {
        id: newLocId,
        world_id: worldId,
        container_id: currentContainerId,
        is_entry_exit: false,
        name: opts.name,
        summary: isHub ? "Passage junction." : opts.name,
        description: isHub
          ? "A connecting corridor junction linking adjoining locations."
          : "A newly connected location awaiting description.",
        environmental_tags: isHub ? ["corridor"] : [],
        is_starting_location: false,
        is_character_starting_location: false,
        is_hub: isHub,
        is_visited: false,
        props: [],
        ui_x: Math.round(st.dropX),
        ui_y: Math.round(st.dropY),
        icon: inferMapIconKey({
          kind: isHub ? "hub" : "location",
          name: opts.name,
          tags: isHub ? ["corridor"] : [],
        }),
      };

      executeDirectEdgeCreation(
        sourceLoc,
        newLoc,
        st.sourceSlot,
        clampEdgeDistanceMeters(
          opts.distanceMeters,
          currentContainerId
            ? DEFAULT_INTERIOR_DISTANCE_METERS
            : DEFAULT_FALLBACK_DISTANCE_METERS
        ),
        true,
        new Set(),
        [...workingLocations, newLoc],
        workingContainers
      );
      setSelectedContainerId(null);
      setSelectedLocId(newLocId);
      setEmptyCanvasModal(null);
    },
    [
      emptyCanvasModal,
      locationMap,
      containerMap,
      workingContainers,
      workingLocations,
      projectedTopology.dynamicPortalIds,
      worldId,
      currentContainerId,
      executeDirectEdgeCreation,
      setEmptyCanvasModal,
      setSelectedContainerId,
      setSelectedLocId,
    ]
  );

  const handleLinkExistingFromEmptyCanvas = useCallback(
    (opts: {
      targetLocationId: string;
      distanceMeters: number;
      sourceSlot?: CompassDirection;
      targetSlot?: CompassDirection;
    }) => {
      if (!emptyCanvasModal) return;
      const st = emptyCanvasModal;
      setEmptyCanvasModal(null);
      initiateConnection({
        sourceKind: st.sourceKind,
        sourceId: st.sourceId,
        sourceSlot: opts.sourceSlot ?? st.sourceSlot,
        targetKind: "location",
        targetId: opts.targetLocationId,
        explicitTargetSlot: opts.targetSlot,
        distanceMeters: opts.distanceMeters,
      });
    },
    [emptyCanvasModal, setEmptyCanvasModal, initiateConnection]
  );

  return {
    executeDirectEdgeCreation,
    initiateConnection,
    handleConfirmPortalPrompt,
    handleConfirmHubCollision,
    handleConfirmEmptyCanvasCreate,
    handleLinkExistingFromEmptyCanvas,
  };
}
