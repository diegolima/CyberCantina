import React, { useCallback, useMemo } from "react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import type { WorldPromptContext } from "../MapDetailsDrawer";
import {
  EmptyCanvasCreateModal,
  GroupIntoContainerModal,
  MapContextMenu,
  MapIconBrowserModal,
  PassageHubCollisionModal,
  StandaloneContainerCreateModal,
  type EmptyCanvasLinkState,
  type ExistingLinkTargetOption,
  type GroupIntoContainerState,
  type MapContextMenuState,
  type PassageHubCollisionState,
  type StandaloneContainerCreateState,
} from "../MapDialogs";
import { computeEdgeClippedSegment, type NodeShapeDescriptor } from "../mapGeometry";
import { PortalPromotionModal } from "../PortalPromotionModal";
import { suggestExistingLinkGeometry } from "../spatialConsistency";
import {
  buildContainerBreadcrumb,
  getLocationOccupiedPorts,
  type ProjectedDepthTopology,
  type PromotionPromptState,
  type SelectedEdgeState,
} from "../topologyProjection";
import { resolveNodeConnectionEndpoint } from "../topologySnapshotOps";

export interface IconBrowserTargetState {
  targetKind: "location" | "container";
  targetId: string;
  kind: "location" | "hub" | "container";
  depth?: 1 | 2 | 3 | 4;
  currentIconKey?: string | null;
  name?: string;
  tags?: string[];
}

export interface TopologyDialogsHostProps {
  mode: "campaign" | "editor";
  unlockLore: boolean;
  revealedEdgeIds: readonly string[];
  currentContainerId: string | null;
  canInspectConsistency: boolean;
  worldContext?: WorldPromptContext;
  workingLocations: LocationNode[];
  workingContainers: LocationContainer[];
  workingEdges: LocationEdge[];
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  contextMenu: MapContextMenuState | null;
  setContextMenu: React.Dispatch<React.SetStateAction<MapContextMenuState | null>>;
  hubCollisionModal: PassageHubCollisionState | null;
  setHubCollisionModal: React.Dispatch<React.SetStateAction<PassageHubCollisionState | null>>;
  emptyCanvasModal: EmptyCanvasLinkState | null;
  setEmptyCanvasModal: React.Dispatch<React.SetStateAction<EmptyCanvasLinkState | null>>;
  groupModal: GroupIntoContainerState | null;
  setGroupModal: React.Dispatch<React.SetStateAction<GroupIntoContainerState | null>>;
  standaloneContainerModal: StandaloneContainerCreateState | null;
  setStandaloneContainerModal: React.Dispatch<
    React.SetStateAction<StandaloneContainerCreateState | null>
  >;
  promotionPrompt: PromotionPromptState | null;
  setPromotionPrompt: React.Dispatch<React.SetStateAction<PromotionPromptState | null>>;
  iconBrowserTarget: IconBrowserTargetState | null;
  setIconBrowserTarget: React.Dispatch<React.SetStateAction<IconBrowserTargetState | null>>;
  usedMapIconKeys: string[];
  setSelectedEdgeState: React.Dispatch<React.SetStateAction<SelectedEdgeState | null>>;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedGhostLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  canDeleteContainer: (contId: string) => { allowed: boolean; reason?: string };
  canDeleteLocation: (locId: string) => { allowed: boolean; reason?: string };
  canConvertLocation: (locId: string) => { allowed: boolean; reason?: string };
  canMoveOutToParent: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; parentLabel: string; reason?: string };
  drillIntoContainer: (contId: string | null) => void;
  handleSetStartingLocation: (locId: string) => void;
  handleConvertLocationToContainer: (locId: string) => void;
  executeImmediateContainerMove: (
    draggedKind: "location" | "container",
    draggedId: string,
    targetContainerId: string | null
  ) => void;
  handleDeleteLocation: (locId: string) => void;
  handleDeleteContainer: (contId: string) => void;
  openEdgeInDrawer: (edgeId: string, groupedEdgeIds?: string[]) => void;
  handleToggleEdgeBlocked: (edgeId: string) => void;
  handleToggleEdgeSecret: (edgeId: string) => void;
  handleDeleteEdge: (edgeId: string) => void;
  handleDeleteEdgeGroup: (edgeIds: string[]) => void;
  patchLocation: (locId: string, patch: Partial<LocationNode>, pushUndo?: boolean) => void;
  patchContainer: (contId: string, patch: Partial<LocationContainer>, pushUndo?: boolean) => void;
  handleConfirmHubCollision: (hubName: string, distanceMeters: number) => void;
  handleConfirmEmptyCanvasCreate: (opts: {
    kind: "location" | "hub" | "container";
    name: string;
    distanceMeters: number;
    containerDepth?: 1 | 2 | 3 | 4;
  }) => void;
  handleLinkExistingFromEmptyCanvas: (opts: {
    targetLocationId: string;
    distanceMeters: number;
    sourceSlot?: CompassDirection;
    targetSlot?: CompassDirection;
  }) => void;
  handleConfirmGroupIntoContainer: (containerName: string) => void;
  handleConfirmStandaloneContainerCreate: (opts: {
    name: string;
    depth: 1 | 2 | 3 | 4;
    createEntryLocation: boolean;
  }) => void;
  handleConfirmPortalPrompt: (
    fromLoc: LocationNode,
    toLoc: LocationNode,
    direction: CompassDirection,
    distanceMeters: number,
    bidirectional: boolean,
    promoteIds: Set<string>,
    explicitTargetSlot?: CompassDirection
  ) => void;
}

export const TopologyDialogsHost: React.FC<TopologyDialogsHostProps> = ({
  mode,
  unlockLore,
  revealedEdgeIds,
  currentContainerId,
  canInspectConsistency,
  worldContext,
  workingLocations,
  workingContainers,
  workingEdges,
  locationMap,
  containerMap,
  projectedTopology,
  fullMapCoords,
  ghostCoords,
  contextMenu,
  setContextMenu,
  hubCollisionModal,
  setHubCollisionModal,
  emptyCanvasModal,
  setEmptyCanvasModal,
  groupModal,
  setGroupModal,
  standaloneContainerModal,
  setStandaloneContainerModal,
  promotionPrompt,
  setPromotionPrompt,
  iconBrowserTarget,
  setIconBrowserTarget,
  usedMapIconKeys,
  setSelectedEdgeState,
  setSelectedContainerId,
  setSelectedGhostLocId,
  setSelectedLocId,
  setInlineEdgeEdit,
  canDeleteContainer,
  canDeleteLocation,
  canConvertLocation,
  canMoveOutToParent,
  drillIntoContainer,
  handleSetStartingLocation,
  handleConvertLocationToContainer,
  executeImmediateContainerMove,
  handleDeleteLocation,
  handleDeleteContainer,
  openEdgeInDrawer,
  handleToggleEdgeBlocked,
  handleToggleEdgeSecret,
  handleDeleteEdge,
  handleDeleteEdgeGroup,
  patchLocation,
  patchContainer,
  handleConfirmHubCollision,
  handleConfirmEmptyCanvasCreate,
  handleLinkExistingFromEmptyCanvas,
  handleConfirmGroupIntoContainer,
  handleConfirmStandaloneContainerCreate,
  handleConfirmPortalPrompt,
}) => {
  const emptyCanvasSourceLoc = useMemo(() => {
    if (!emptyCanvasModal) return null;
    return resolveNodeConnectionEndpoint({
      kind: emptyCanvasModal.sourceKind,
      id: emptyCanvasModal.sourceId,
      locationMap,
      containerMap,
      workingContainers,
      workingLocations,
      dynamicPortalIds: projectedTopology.dynamicPortalIds,
    }).loc;
  }, [
    emptyCanvasModal,
    locationMap,
    containerMap,
    workingContainers,
    workingLocations,
    projectedTopology.dynamicPortalIds,
  ]);

  const emptyCanvasSourceOccupiedPorts = useMemo(() => {
    if (!emptyCanvasSourceLoc) return new Map<CompassDirection, string>();
    return getLocationOccupiedPorts(emptyCanvasSourceLoc.id, workingEdges, locationMap);
  }, [emptyCanvasSourceLoc, workingEdges, locationMap]);

  const emptyCanvasExistingTargets = useMemo<ExistingLinkTargetOption[]>(() => {
    if (!emptyCanvasSourceLoc) return [];
    const sourceLoc = emptyCanvasSourceLoc;
    return workingLocations
      .filter((loc) => loc.id !== sourceLoc.id)
      .map((loc) => {
        const alreadyLinked = workingEdges.some(
          (e) =>
            (e.from_location_id === sourceLoc.id && e.to_location_id === loc.id) ||
            (e.from_location_id === loc.id && e.to_location_id === sourceLoc.id)
        );
        return {
          location: loc,
          breadcrumb: buildContainerBreadcrumb(loc.container_id, workingContainers),
          alreadyLinked,
          occupiedPorts: getLocationOccupiedPorts(loc.id, workingEdges, locationMap),
          isPortal: projectedTopology.dynamicPortalIds.has(loc.id),
        };
      });
  }, [
    emptyCanvasSourceLoc,
    locationMap,
    workingContainers,
    workingLocations,
    workingEdges,
    projectedTopology.dynamicPortalIds,
  ]);

  const handleSuggestExistingLink = useCallback(
    (targetLocationId: string) => {
      if (!emptyCanvasModal || !emptyCanvasSourceLoc || !canInspectConsistency) {
        return null;
      }
      const targetOccupied = getLocationOccupiedPorts(
        targetLocationId,
        workingEdges,
        locationMap
      );
      return suggestExistingLinkGeometry({
        fromLocationId: emptyCanvasSourceLoc.id,
        toLocationId: targetLocationId,
        draggedSourceSlot: emptyCanvasModal.sourceSlot,
        sourceOccupiedPorts: new Set(emptyCanvasSourceOccupiedPorts.keys()),
        targetOccupiedPorts: new Set(targetOccupied.keys()),
        scopeContainerId: currentContainerId,
        containers: workingContainers,
        locations: workingLocations,
        edges: workingEdges,
        options: { mode, unlockLore, revealedEdgeIds },
      });
    },
    [
      canInspectConsistency,
      emptyCanvasModal,
      emptyCanvasSourceLoc,
      emptyCanvasSourceOccupiedPorts,
      workingEdges,
      locationMap,
      currentContainerId,
      workingContainers,
      workingLocations,
      mode,
      unlockLore,
      revealedEdgeIds,
    ]
  );

  const handleSuggestPortalLinkGeometry = useCallback(
    (fromLocId: string, toLocId: string, direction: CompassDirection) => {
      if (!canInspectConsistency) return null;
      const srcOcc = getLocationOccupiedPorts(fromLocId, workingEdges, locationMap);
      const tgtOcc = getLocationOccupiedPorts(toLocId, workingEdges, locationMap);
      return suggestExistingLinkGeometry({
        fromLocationId: fromLocId,
        toLocationId: toLocId,
        draggedSourceSlot: direction,
        sourceOccupiedPorts: new Set(srcOcc.keys()),
        targetOccupiedPorts: new Set(tgtOcc.keys()),
        scopeContainerId: currentContainerId,
        containers: workingContainers,
        locations: workingLocations,
        edges: workingEdges,
        options: { mode, unlockLore, revealedEdgeIds },
      });
    },
    [
      canInspectConsistency,
      workingEdges,
      locationMap,
      currentContainerId,
      workingContainers,
      workingLocations,
      mode,
      unlockLore,
      revealedEdgeIds,
    ]
  );

  return (
    <>
          {/* Context Menu & Dialogs */}
          <MapContextMenu
            menu={contextMenu}
            locations={workingLocations}
            containers={workingContainers}
            edges={workingEdges}
            mode={mode}
            unlockLore={unlockLore}
            canDeleteContainer={canDeleteContainer}
            canDeleteLocation={canDeleteLocation}
            canConvertLocation={canConvertLocation}
            canMoveOutToParent={canMoveOutToParent}
            onClose={() => setContextMenu(null)}
            onInspect={(kind, id) => {
              setSelectedEdgeState(null);
              if (kind === "location") {
                setSelectedContainerId(null);
                setSelectedGhostLocId(null);
                setSelectedLocId(id);
              } else {
                setSelectedLocId(null);
                setSelectedGhostLocId(null);
                setSelectedContainerId(id);
              }
            }}
            onEnterContainer={drillIntoContainer}
            onSetStartingLocation={handleSetStartingLocation}
            onConvertToContainer={handleConvertLocationToContainer}
            onMoveOutToParent={(kind, id) => {
              const parentId =
                kind === "location"
                  ? locationMap.get(id)?.container_id
                  : containerMap.get(id)?.parent_container_id;
              const grandParentId = parentId
                ? containerMap.get(parentId)?.parent_container_id ?? null
                : null;
              executeImmediateContainerMove(kind, id, grandParentId);
            }}
            onDeleteLocation={handleDeleteLocation}
            onDeleteContainer={handleDeleteContainer}
            onEditEdgeDistance={(edgeId) => {
              const edge = workingEdges.find((e) => e.id === edgeId);
              if (!edge) return;
              const projected = projectedTopology.projectedEdges.find(
                (pe) =>
                  pe.rawEdge.id === edgeId ||
                  pe.groupedEdges?.some((ge) => ge.id === edgeId)
              );
              const ghostProj = projected
                ? undefined
                : projectedTopology.ghostEdges.find(
                    (ge) => ge.rawEdge.id === edgeId
                  );
              const srcId =
                projected?.sourceNodeId ??
                ghostProj?.sourceNodeId ??
                edge.from_location_id;
              const tgtId =
                projected?.targetNodeId ??
                ghostProj?.targetNodeId ??
                edge.to_location_id;
              const p1 =
                (ghostProj && srcId === ghostProj.externalLocationId
                  ? ghostCoords[srcId]
                  : fullMapCoords[srcId]) ?? { x: 0, y: 0 };
              const p2 =
                (ghostProj && tgtId === ghostProj.externalLocationId
                  ? ghostCoords[tgtId]
                  : fullMapCoords[tgtId]) ?? { x: 0, y: 0 };
              const shapeFor = (id: string): NodeShapeDescriptor => {
                if (ghostProj && id === ghostProj.externalLocationId) {
                  return { kind: "ghost" };
                }
                if (containerMap.has(id)) return { kind: "container" };
                return locationMap.get(id)?.is_hub
                  ? { kind: "hub" }
                  : { kind: "location" };
              };
              const clipped = computeEdgeClippedSegment(
                p1,
                shapeFor(srcId),
                p2,
                shapeFor(tgtId)
              );
              setInlineEdgeEdit({
                edgeId,
                midX: clipped.midX,
                midY: clipped.midY,
                value: String(edge.distance_meters),
              });
            }}
            onInspectEdge={openEdgeInDrawer}
            onToggleEdgeBlocked={handleToggleEdgeBlocked}
            onToggleEdgeSecret={handleToggleEdgeSecret}
            onDeleteEdge={handleDeleteEdge}
            onDeleteEdgeGroup={handleDeleteEdgeGroup}
            onSetLocationAnchor={
              canInspectConsistency
                ? (locId, anchorId) =>
                    patchLocation(locId, { anchor_location_id: anchorId }, true)
                : undefined
            }
          />

          <PassageHubCollisionModal
            state={hubCollisionModal}
            onCancel={() => setHubCollisionModal(null)}
            onConfirm={handleConfirmHubCollision}
          />

          <EmptyCanvasCreateModal
            state={emptyCanvasModal}
            sourceContainerId={emptyCanvasSourceLoc?.container_id ?? null}
            sourceOccupiedPorts={emptyCanvasSourceOccupiedPorts}
            existingTargets={emptyCanvasExistingTargets}
            onSuggestExistingLink={handleSuggestExistingLink}
            onCancel={() => setEmptyCanvasModal(null)}
            onCreate={handleConfirmEmptyCanvasCreate}
            onLinkExisting={handleLinkExistingFromEmptyCanvas}
          />

          <GroupIntoContainerModal
            state={groupModal}
            onCancel={() => setGroupModal(null)}
            onConfirm={handleConfirmGroupIntoContainer}
          />

          <StandaloneContainerCreateModal
            state={standaloneContainerModal}
            onCancel={() => setStandaloneContainerModal(null)}
            onCreate={handleConfirmStandaloneContainerCreate}
          />

          <PortalPromotionModal
            promotionPrompt={promotionPrompt}
            containerMap={containerMap}
            dynamicPortalIds={projectedTopology.dynamicPortalIds}
            edges={workingEdges}
            locationMap={locationMap}
            onSuggestLinkGeometry={handleSuggestPortalLinkGeometry}
            onChangePrompt={setPromotionPrompt}
            onConfirm={handleConfirmPortalPrompt}
          />

          <MapIconBrowserModal
            isOpen={Boolean(iconBrowserTarget)}
            title={iconBrowserTarget?.name || "Element"}
            currentIconKey={iconBrowserTarget?.currentIconKey}
            kind={iconBrowserTarget?.kind ?? "location"}
            depth={iconBrowserTarget?.depth}
            genre={worldContext?.genre}
            elementName={iconBrowserTarget?.name}
            elementTags={iconBrowserTarget?.tags}
            usedIconKeys={usedMapIconKeys}
            onSelect={(iconKey) => {
              if (!iconBrowserTarget) return;
              if (iconBrowserTarget.targetKind === "container") {
                patchContainer(iconBrowserTarget.targetId, { icon: iconKey }, true);
              } else {
                patchLocation(iconBrowserTarget.targetId, { icon: iconKey }, true);
              }
            }}
            onClose={() => setIconBrowserTarget(null)}
          />
    </>
  );
};
