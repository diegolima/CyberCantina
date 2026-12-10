import React, { useCallback, useEffect } from "react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../types";
import {
  LOCATION_PORT_RADIUS,
  PORT_HIT_RADIUS,
  PORT_TOUCH_HIT_RADIUS,
  TAP_MOVE_THRESHOLD_PX,
} from "./mapGeometry";
import type { EmptyCanvasLinkState, GroupIntoContainerState } from "./MapDialogs";
import { isValidContainerDrop } from "./mapValidation";
import {
  advanceCycleSlotEdge,
  getSortedOutgoingEdgesOnSlot,
} from "./multiEdgeSlots";
import {
  hitTestSameLocationPortAt,
  hitTestTopologyNodeAt,
  hitTestTopologyPortAt,
  commitCanvasDropCoordinates,
} from "./topologyHitTest";
export {
  hitTestSameLocationPortAt,
  hitTestTopologyNodeAt,
  hitTestTopologyPortAt,
  commitCanvasDropCoordinates,
};
import {
  DEFAULT_EXTERIOR_DISTANCE_METERS,
  DEFAULT_FALLBACK_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  clientToWorldPoint,
  type LinkDragState,
  type NodeDragState,
  type PortReassignDragState,
  type ProjectedDepthTopology,
} from "./topologyProjection";

export interface UseTopologyPointerDragParams {
  nodeDrag: NodeDragState | null;
  setNodeDrag: React.Dispatch<React.SetStateAction<NodeDragState | null>>;
  linkDrag: LinkDragState | null;
  setLinkDrag: React.Dispatch<React.SetStateAction<LinkDragState | null>>;
  portReassignDrag?: PortReassignDragState | null;
  setPortReassignDrag?: React.Dispatch<
    React.SetStateAction<PortReassignDragState | null>
  >;
  occupiedSlotsByLocId?: Map<string, Set<CompassDirection>>;
  onReassignEdgeSlot?: (edgeId: string, nextSlot: CompassDirection) => boolean | void;
  onSelectEdgePair?: (edgeId: string) => void;
  pan: { x: number; y: number };
  zoom: number;
  svgRef: React.RefObject<SVGSVGElement | null>;
  viewportGroupRef: React.RefObject<SVGGElement | null>;
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  currentContainerId: string | null;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges?: LocationEdge[];
  selectedEdgeId?: string | null;
  mode: "editor" | "campaign";
  propContainers: LocationContainer[];
  propLocations: LocationNode[];
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedGhostLocId: React.Dispatch<React.SetStateAction<string | null>>;
  onMoveGhostNode: (externalLocId: string, x: number, y: number) => void;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  setGroupModal: React.Dispatch<React.SetStateAction<GroupIntoContainerState | null>>;
  setEmptyCanvasModal: React.Dispatch<React.SetStateAction<EmptyCanvasLinkState | null>>;
  executeImmediateContainerMove: (
    kind: "location" | "container",
    id: string,
    targetContainerId: string | null
  ) => void;
  patchLocation: (
    locId: string,
    patch: Partial<LocationNode>,
    pushUndo?: boolean
  ) => void;
  patchContainer: (
    contId: string,
    patch: Partial<LocationContainer>,
    pushUndo?: boolean
  ) => void;
  initiateConnection: (params: {
    sourceKind: "location" | "container";
    sourceId: string;
    sourceSlot: CompassDirection;
    targetKind: "location" | "container";
    targetId: string;
    explicitTargetSlot?: CompassDirection;
  }) => void;
  canAddContainerHere: boolean;
  availableContainerDepthsHere: Array<1 | 2 | 3 | 4>;
}

export function useTopologyPointerDrag({
  nodeDrag,
  setNodeDrag,
  linkDrag,
  setLinkDrag,
  portReassignDrag = null,
  setPortReassignDrag,
  occupiedSlotsByLocId,
  onReassignEdgeSlot,
  onSelectEdgePair,
  pan,
  zoom,
  svgRef,
  viewportGroupRef,
  projectedTopology,
  fullMapCoords,
  currentContainerId,
  workingContainers,
  workingLocations,
  workingEdges = [],
  selectedEdgeId = null,
  mode,
  propContainers,
  propLocations,
  locationMap,
  containerMap,
  setSelectedContainerId,
  setSelectedLocId,
  setSelectedGhostLocId,
  onMoveGhostNode,
  setStatusNotice,
  setGroupModal,
  setEmptyCanvasModal,
  executeImmediateContainerMove,
  patchLocation,
  patchContainer,
  initiateConnection,
  canAddContainerHere,
  availableContainerDepthsHere,
}: UseTopologyPointerDragParams) {
  // Hit-testing helper in world coords
  const hitTestNodeAt = useCallback(
    (
      wx: number,
      wy: number,
      excludeKey?: { kind: "location" | "container"; id: string }
    ): { kind: "location" | "container"; id: string } | null =>
      hitTestTopologyNodeAt(wx, wy, projectedTopology, fullMapCoords, excludeKey),
    [projectedTopology, fullMapCoords]
  );

  // Hit-test compass port dots during link drag
  const hitTestPortAt = useCallback(
    (
      wx: number,
      wy: number,
      excludeKind: "location" | "container",
      excludeId: string,
      portHitRadius?: number
    ): { kind: "location" | "container"; id: string; slot?: CompassDirection } | null =>
      hitTestTopologyPortAt(
        wx,
        wy,
        projectedTopology,
        fullMapCoords,
        excludeKind,
        excludeId,
        portHitRadius
      ),
    [projectedTopology, fullMapCoords]
  );

  // Global window pointer move / up / cancel listeners for nodeDrag, linkDrag & portReassignDrag
  useEffect(() => {
    if (!nodeDrag && !linkDrag && !portReassignDrag) return;

    const handleMove = (ev: PointerEvent) => {
      const wpt = clientToWorldPoint(
        ev.clientX,
        ev.clientY,
        svgRef.current,
        viewportGroupRef.current,
        pan,
        zoom
      );

      if (
        nodeDrag &&
        (nodeDrag.pointerId === undefined || ev.pointerId === nodeDrag.pointerId)
      ) {
        const distPx = Math.hypot(
          ev.clientX - nodeDrag.startClientX,
          ev.clientY - nodeDrag.startClientY
        );
        const hasMoved = nodeDrag.hasMoved || distPx > TAP_MOVE_THRESHOLD_PX;
        const currX = Math.round(wpt.x - nodeDrag.pointerOffsetX);
        const currY = Math.round(wpt.y - nodeDrag.pointerOffsetY);

        let hoverTarget: typeof nodeDrag.hoverTarget = null;
        if (hasMoved && nodeDrag.kind !== "ghost") {
          const hit = hitTestNodeAt(currX, currY, {
            kind: nodeDrag.kind,
            id: nodeDrag.id,
          });
          if (hit) {
            const check = isValidContainerDrop({
              draggedKind: nodeDrag.kind,
              draggedId: nodeDrag.id,
              targetKind: hit.kind,
              targetId: hit.id,
              currentContainerId,
              containers: workingContainers,
              locations: workingLocations,
              campaignMode: mode === "campaign",
              originalContainers: propContainers,
              originalLocations: propLocations,
            });
            hoverTarget = {
              kind: hit.kind,
              id: hit.id,
              valid: check.valid,
              reason: check.reason,
            };
          }
        }
        setNodeDrag((prev) =>
          prev ? { ...prev, currX, currY, hasMoved, hoverTarget } : null
        );
      }

      if (
        linkDrag &&
        (linkDrag.pointerId === undefined || ev.pointerId === linkDrag.pointerId)
      ) {
        const hitRadius =
          linkDrag.pointerType === "touch"
            ? PORT_TOUCH_HIT_RADIUS
            : PORT_HIT_RADIUS;
        const portHit = hitTestPortAt(
          wpt.x,
          wpt.y,
          linkDrag.sourceKind,
          linkDrag.sourceId,
          hitRadius
        );
        setLinkDrag((prev) =>
          prev
            ? {
                ...prev,
                currX: wpt.x,
                currY: wpt.y,
                hoverTarget: portHit,
              }
            : null
        );
      }

      if (
        portReassignDrag &&
        setPortReassignDrag &&
        (portReassignDrag.pointerId === undefined ||
          ev.pointerId === portReassignDrag.pointerId)
      ) {
        const distPx = Math.hypot(
          ev.clientX - portReassignDrag.startClientX,
          ev.clientY - portReassignDrag.startClientY
        );
        const hasMoved =
          portReassignDrag.hasMoved || distPx > TAP_MOVE_THRESHOLD_PX;
        const hitRadius =
          portReassignDrag.pointerType === "touch"
            ? PORT_TOUCH_HIT_RADIUS
            : PORT_HIT_RADIUS;
        const locCenter = fullMapCoords[portReassignDrag.locationId];
        if (
          locCenter &&
          Math.hypot(wpt.x - locCenter.x, wpt.y - locCenter.y) >
            LOCATION_PORT_RADIUS + 18
        ) {
          const portHit = hitTestPortAt(
            wpt.x,
            wpt.y,
            "location",
            portReassignDrag.locationId,
            hitRadius
          );
          setPortReassignDrag(null);
          setLinkDrag({
            sourceKind: "location",
            sourceId: portReassignDrag.locationId,
            sourceSlot: portReassignDrag.fromSlot,
            pointerId: portReassignDrag.pointerId,
            pointerType: portReassignDrag.pointerType,
            startX: portReassignDrag.startX,
            startY: portReassignDrag.startY,
            currX: wpt.x,
            currY: wpt.y,
            hoverTarget: portHit,
          });
          return;
        }
        const occupied =
          occupiedSlotsByLocId?.get(portReassignDrag.locationId) ??
          new Set<CompassDirection>();
        const hit = hitTestSameLocationPortAt(
          wpt.x,
          wpt.y,
          fullMapCoords[portReassignDrag.locationId],
          occupied,
          portReassignDrag.fromSlot,
          hitRadius
        );
        setPortReassignDrag((prev) =>
          prev
            ? {
                ...prev,
                currX: wpt.x,
                currY: wpt.y,
                hasMoved,
                hoverSlot: hit?.slot ?? null,
                hoverSlotBlocked: Boolean(hit?.blocked),
              }
            : null
        );
      }
    };

    const handleUp = (ev: PointerEvent) => {
      if (
        nodeDrag &&
        (nodeDrag.pointerId === undefined || ev.pointerId === nodeDrag.pointerId)
      ) {
        if (!nodeDrag.hasMoved) {
          // Treat as Left Click -> select & inspect
          if (nodeDrag.kind === "location") {
            setSelectedContainerId(null);
            setSelectedGhostLocId(null);
            setSelectedLocId(nodeDrag.id);
          } else if (nodeDrag.kind === "ghost") {
            setSelectedContainerId(null);
            setSelectedLocId(null);
            setSelectedGhostLocId(nodeDrag.id);
          } else {
            setSelectedGhostLocId(null);
            setSelectedContainerId(nodeDrag.id);
          }
          setNodeDrag(null);
          return;
        }

        if (nodeDrag.kind === "ghost") {
          onMoveGhostNode(nodeDrag.id, nodeDrag.currX, nodeDrag.currY);
          setNodeDrag(null);
          return;
        }

        // Check if released over a breadcrumb drop zone first
        const el =
          typeof document !== "undefined"
            ? document.elementFromPoint(ev.clientX, ev.clientY)
            : null;
        const crumbEl = el?.closest?.("[data-breadcrumb-drop]");
        if (crumbEl) {
          const targetCidRaw = crumbEl.getAttribute("data-breadcrumb-drop");
          const targetCid = targetCidRaw === "__root__" ? null : targetCidRaw;
          if (targetCid !== currentContainerId) {
            const check = isValidContainerDrop({
              draggedKind: nodeDrag.kind,
              draggedId: nodeDrag.id,
              targetKind: targetCid ? "container" : "root",
              targetId: targetCid ?? undefined,
              currentContainerId: targetCid,
              containers: workingContainers,
              locations: workingLocations,
              campaignMode: mode === "campaign",
              originalContainers: propContainers,
              originalLocations: propLocations,
            });
            if (check.valid) {
              executeImmediateContainerMove(
                nodeDrag.kind,
                nodeDrag.id,
                targetCid
              );
            } else {
              setStatusNotice(check.reason || "Cannot move element out here.");
            }
            setNodeDrag(null);
            return;
          }
        }

        const ht = nodeDrag.hoverTarget;
        if (ht) {
          if (!ht.valid) {
            // Invalid drop target -> snap back cleanly
            setStatusNotice(
              ht.reason || "Invalid drop target under container depth rules."
            );
            setNodeDrag(null);
            return;
          }

          if (ht.kind === "container") {
            executeImmediateContainerMove(nodeDrag.kind, nodeDrag.id, ht.id);
            setNodeDrag(null);
            return;
          }

          // Valid L0-on-L0 drop -> open Container Name confirmation modal
          if (ht.kind === "location" && nodeDrag.kind === "location") {
            const draggedLoc = locationMap.get(nodeDrag.id);
            const targetLoc = locationMap.get(ht.id);
            if (draggedLoc && targetLoc) {
              setGroupModal({
                draggedLoc,
                targetLoc,
                parentContainerId: currentContainerId,
              });
            }
            setNodeDrag(null);
            return;
          }
        }

        // Dropped onto open canvas -> persist new coordinates with undo support
        commitCanvasDropCoordinates({
          kind: nodeDrag.kind,
          id: nodeDrag.id,
          x: nodeDrag.currX,
          y: nodeDrag.currY,
          locationMap,
          containerMap,
          patchLocation,
          patchContainer,
        });
        setNodeDrag(null);
      }

      if (
        linkDrag &&
        (linkDrag.pointerId === undefined || ev.pointerId === linkDrag.pointerId)
      ) {
        const wpt = clientToWorldPoint(
          ev.clientX,
          ev.clientY,
          svgRef.current,
          viewportGroupRef.current,
          pan,
          zoom
        );
        const hitRadius =
          linkDrag.pointerType === "touch"
            ? PORT_TOUCH_HIT_RADIUS
            : PORT_HIT_RADIUS;
        const dropTarget = hitTestPortAt(
          wpt.x,
          wpt.y,
          linkDrag.sourceKind,
          linkDrag.sourceId,
          hitRadius
        );
        if (dropTarget) {
          initiateConnection({
            sourceKind: linkDrag.sourceKind,
            sourceId: linkDrag.sourceId,
            sourceSlot: linkDrag.sourceSlot,
            targetKind: dropTarget.kind,
            targetId: dropTarget.id,
            explicitTargetSlot: dropTarget.slot,
          });
        } else if (
          Math.hypot(linkDrag.currX - linkDrag.startX, linkDrag.currY - linkDrag.startY) <=
          14
        ) {
          if (linkDrag.sourceKind === "location") {
            const sortedSlotEdges = getSortedOutgoingEdgesOnSlot(
              linkDrag.sourceId,
              linkDrag.sourceSlot,
              workingEdges,
              locationMap
            );
            if (sortedSlotEdges.length >= 2) {
              const next = advanceCycleSlotEdge(
                sortedSlotEdges,
                selectedEdgeId,
                locationMap
              );
              if (next) {
                onSelectEdgePair?.(next.edge.id);
                setStatusNotice(
                  `Selected link ${next.index + 1}/${sortedSlotEdges.length} on ${linkDrag.sourceSlot} (${next.destName}).`
                );
              }
            }
          }
        } else {
          const srcLoc =
            linkDrag.sourceKind === "location"
              ? locationMap.get(linkDrag.sourceId)
              : undefined;
          const srcName =
            linkDrag.sourceKind === "location"
              ? srcLoc?.name ?? "Location"
              : containerMap.get(linkDrag.sourceId)?.name ?? "Container";
          const defaultDistanceMeters =
            linkDrag.sourceKind === "container"
              ? DEFAULT_EXTERIOR_DISTANCE_METERS
              : srcLoc?.container_id
              ? DEFAULT_INTERIOR_DISTANCE_METERS
              : DEFAULT_FALLBACK_DISTANCE_METERS;
          setEmptyCanvasModal({
            sourceKind: linkDrag.sourceKind,
            sourceId: linkDrag.sourceId,
            sourceName: srcName,
            sourceSlot: linkDrag.sourceSlot,
            dropX: Math.round(wpt.x),
            dropY: Math.round(wpt.y),
            canCreateContainer: canAddContainerHere,
            availableDepths: availableContainerDepthsHere,
            defaultDistanceMeters,
          });
        }
        setLinkDrag(null);
      }

      if (
        portReassignDrag &&
        setPortReassignDrag &&
        (portReassignDrag.pointerId === undefined ||
          ev.pointerId === portReassignDrag.pointerId)
      ) {
        if (!portReassignDrag.hasMoved) {
          onSelectEdgePair?.(portReassignDrag.edgeId);
          setPortReassignDrag(null);
          return;
        }
        const wpt = clientToWorldPoint(
          ev.clientX,
          ev.clientY,
          svgRef.current,
          viewportGroupRef.current,
          pan,
          zoom
        );
        const hitRadius =
          portReassignDrag.pointerType === "touch"
            ? PORT_TOUCH_HIT_RADIUS
            : PORT_HIT_RADIUS;
        const locCenter = fullMapCoords[portReassignDrag.locationId];
        if (
          locCenter &&
          Math.hypot(wpt.x - locCenter.x, wpt.y - locCenter.y) >
            LOCATION_PORT_RADIUS + 18
        ) {
          const portHit = hitTestPortAt(
            wpt.x,
            wpt.y,
            "location",
            portReassignDrag.locationId,
            hitRadius
          );
          setPortReassignDrag(null);
          setLinkDrag({
            sourceKind: "location",
            sourceId: portReassignDrag.locationId,
            sourceSlot: portReassignDrag.fromSlot,
            pointerId: portReassignDrag.pointerId,
            pointerType: portReassignDrag.pointerType,
            startX: portReassignDrag.startX,
            startY: portReassignDrag.startY,
            currX: wpt.x,
            currY: wpt.y,
            hoverTarget: portHit,
          });
          return;
        }
        const occupied =
          occupiedSlotsByLocId?.get(portReassignDrag.locationId) ??
          new Set<CompassDirection>();
        const hit = hitTestSameLocationPortAt(
          wpt.x,
          wpt.y,
          fullMapCoords[portReassignDrag.locationId],
          occupied,
          portReassignDrag.fromSlot,
          hitRadius
        );
        if (hit && hit.slot !== portReassignDrag.fromSlot) {
          onReassignEdgeSlot?.(portReassignDrag.edgeId, hit.slot);
        }
        setPortReassignDrag(null);
      }
    };

    const handleCancel = (ev?: PointerEvent) => {
      if (
        nodeDrag &&
        (!ev || nodeDrag.pointerId === undefined || ev.pointerId === nodeDrag.pointerId)
      ) {
        setNodeDrag(null);
      }
      if (
        linkDrag &&
        (!ev || linkDrag.pointerId === undefined || ev.pointerId === linkDrag.pointerId)
      ) {
        setLinkDrag(null);
      }
      if (
        portReassignDrag &&
        setPortReassignDrag &&
        (!ev ||
          portReassignDrag.pointerId === undefined ||
          ev.pointerId === portReassignDrag.pointerId)
      ) {
        setPortReassignDrag(null);
      }
    };

    const handleBlur = () => handleCancel();

    window.addEventListener("pointermove", handleMove);
    window.addEventListener("pointerup", handleUp);
    window.addEventListener("pointercancel", handleCancel);
    window.addEventListener("blur", handleBlur);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
      window.removeEventListener("pointercancel", handleCancel);
      window.removeEventListener("blur", handleBlur);
    };
  }, [
    nodeDrag,
    linkDrag,
    portReassignDrag,
    setPortReassignDrag,
    occupiedSlotsByLocId,
    onReassignEdgeSlot,
    onSelectEdgePair,
    fullMapCoords,
    pan,
    zoom,
    hitTestNodeAt,
    hitTestPortAt,
    currentContainerId,
    workingContainers,
    workingLocations,
    workingEdges,
    selectedEdgeId,
    mode,
    propContainers,
    propLocations,
    executeImmediateContainerMove,
    onMoveGhostNode,
    setSelectedGhostLocId,
    locationMap,
    containerMap,
    patchLocation,
    patchContainer,
    initiateConnection,
    canAddContainerHere,
    availableContainerDepthsHere,
    setEmptyCanvasModal,
    setGroupModal,
    setLinkDrag,
    setNodeDrag,
    setSelectedContainerId,
    setSelectedLocId,
    setStatusNotice,
    svgRef,
    viewportGroupRef,
  ]);

  return { hitTestNodeAt, hitTestPortAt };
}
