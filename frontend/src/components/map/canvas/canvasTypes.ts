import type React from "react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  CompassDirection,
  ExternalMapFocusHighlight,
  LocationContainer,
  LocationEdge,
  LocationNode,
  PartyRecord,
} from "../../../types";
import type { ProjectedMapPresenceModel } from "../../../utils/mapPresence";
import {
  resolvePlayerMapEdgeAccess,
  type CampaignSpatialAccessContext,
} from "../../../utils/spatialAccessHelpers";
import type { MapContextMenuState } from "../MapDialogs";
import type { PaletteItemKind } from "../MapPaletteBar";
import type {
  ConsistencyReport,
  EdgeConsistencyDiagnostic,
  ReconciliationAdjustment,
} from "../spatialConsistency";
import {
  computeDistanceBadgeWidth,
  computeEdgeClippedSegment,
  type NodeShapeDescriptor,
} from "../mapGeometry";
import {
  DEFAULT_FALLBACK_DISTANCE_METERS,
  canonicalEdgePairKey,
  formatBundleTravelDuration,
  formatDistanceCompact,
  formatExitTravelPhrase,
  formatTravelDuration,
  getAdaptiveDistanceStep,
  parseCommittedEdgeDistance,
  resolveBidirectionalProjectedBundle,
  resolvePortConnectionPreview,
  worldPointToWrapperPoint,
  type LinkDragState,
  type NodeDragState,
  type PortReassignDragState,
  type ProjectedDepthTopology,
  type SelectedEdgeState,
} from "../topologyProjection";
import type { MapViewBox } from "../mapGeometry";

export interface SpatialTopologyCanvasProps {
  svgRef: React.RefObject<SVGSVGElement>;
  canvasWrapRef?: React.RefObject<HTMLDivElement>;
  viewportGroupRef: React.RefObject<SVGGElement>;
  panDragRef: React.MutableRefObject<{
    active: boolean;
    moved: boolean;
    button: number;
    startClientX: number;
    startClientY: number;
    origPanX: number;
    origPanY: number;
  }>;
  mode: "campaign" | "editor";
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
  pan: { x: number; y: number };
  setPan: React.Dispatch<React.SetStateAction<{ x: number; y: number }>>;
  nodeDrag: NodeDragState | null;
  setNodeDrag: React.Dispatch<React.SetStateAction<NodeDragState | null>>;
  linkDrag: LinkDragState | null;
  setLinkDrag: React.Dispatch<React.SetStateAction<LinkDragState | null>>;
  portReassignDrag?: PortReassignDragState | null;
  setPortReassignDrag?: React.Dispatch<
    React.SetStateAction<PortReassignDragState | null>
  >;
  hoveredNodeKey: string | null;
  setHoveredNodeKey: React.Dispatch<React.SetStateAction<string | null>>;
  projectedTopology: ProjectedDepthTopology;
  workingEdges?: LocationEdge[];
  locationMap?: Map<string, LocationNode>;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords?: Record<string, { x: number; y: number }>;
  selectedContainer: LocationContainer | null;
  selectedLocation: LocationNode | null;
  selectedGhostLocId?: string | null;
  activeLoc: LocationNode | undefined;
  activeNeighborIds: Set<string>;
  unreachableSet: Set<string>;
  occupiedSlotsByLocId: Map<string, Set<CompassDirection>>;
  isMutatingLocked: boolean;
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  statusNotice: string | null;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedGhostLocId?: React.Dispatch<React.SetStateAction<string | null>>;
  selectedEdgeState?: SelectedEdgeState | null;
  onSelectEdgePair?: (edgeId: string) => void;
  onSelectEdgeBundle?: (edgeIds: string[]) => void;
  onClearEdgeSelection?: () => void;
  setContextMenu: React.Dispatch<React.SetStateAction<MapContextMenuState | null>>;
  openContextMenuAt: (e: React.MouseEvent, target: MapContextMenuState["target"]) => void;
  handleUpdateEdgeDistance: (edgeId: string, distanceMeters: number) => void;
  handleDeleteEdge: (edgeId: string) => void;
  handleDeleteEdgeGroup: (edgeIds: string[]) => void;
  onReassignEdgeSlot?: (edgeId: string, nextSlot: CompassDirection) => boolean | void;
  onStartTouchPortLink?: (locationId: string, slot: CompassDirection) => void;
  drillIntoContainer: (contId: string | null) => void;
  onJumpToContainer?: (containerId: string | null, focusLocId?: string) => void;
  handleCenter?: () => void;
  isMobileViewport?: boolean;
  undoCount?: number;
  onUndo?: () => void;
  validationMessage?: string | null;
  unreachableCount?: number;
  onFocusInvalid?: () => void;
  canAddContainerHere?: boolean;
  onQuickAdd?: (kind: PaletteItemKind) => void;
  isAutoLayoutPreviewing?: boolean;
  onApplyAutoLayout?: () => void;
  onResetAutoLayout?: () => void;
  consistencyReport?: ConsistencyReport | null;
  unlockLore?: boolean;
  parties?: PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  projectedPresence?: ProjectedMapPresenceModel;
  externalFocusHighlight?: ExternalMapFocusHighlight | null;
  reconcilePreview?: {
    containerId: string | null;
    adjustments: ReconciliationAdjustment[];
    byEdgeId: Record<string, ReconciliationAdjustment>;
  } | null;
  onApplyReconcilePreview?: () => void;
  onCancelReconcilePreview?: () => void;
  pickerMode?: boolean;
  onPickerLocationClick?: (locationId: string) => void;
  onPickerLocationDoubleClick?: (locationId: string) => void;
  pickerPreviewOverlay?: React.ReactNode;
  pickerDisabledLocationIds?: ReadonlySet<string>;
  pickerDisabledReasonByLocationId?: ReadonlyMap<string, string>;
  pickerDimmedContainerIds?: ReadonlySet<string>;
  spatialAccessContext?: CampaignSpatialAccessContext | null;
}

export type CanvasPendingTapTarget =
  | { kind: "location" | "container" | "ghost"; id: string }
  | { kind: "edge-select"; select: () => void }
  | { kind: "edge-preview"; pairKey: string }
  | null;

export interface HoveredPortState {
  locationId: string;
  slot: CompassDirection;
}

export interface ArmedTouchPortState {
  locationId: string;
  edgeId: string;
  slot: CompassDirection;
  edgeCount?: number;
}

export type RenderedEdgeSource = Pick<
  LocationEdge,
  | "id"
  | "distance_meters"
  | "speed_modifier"
  | "travel_mode"
  | "obstacles"
  | "is_blocked"
  | "is_secret"
  | "direction_label"
> & {
  sourceNodeId: string;
  targetNodeId: string;
  isAggregated: boolean;
  isUndiscoveredSecret: boolean;
  containsBlockedEdge: boolean;
  containsUndiscoveredSecretEdge: boolean;
  containsObstacles: boolean;
  rawEdge: LocationEdge;
  pairEdges?: LocationEdge[];
  groupedEdges?: LocationEdge[];
  passagePairCount?: number;
  maxDistanceMeters?: number;
};

export interface RenderedEdgeModel {
  edge: RenderedEdgeSource;
  clipped: ReturnType<typeof computeEdgeClippedSegment>;
  isDirect: boolean;
  isSelected: boolean;
  blockedCue: boolean;
  accessCueKind?: "none" | "blocked" | "accessible" | "branch_unlocked";
  secretCue: boolean;
  hasLockedCue: boolean;
  hasNonEuclideanCue: boolean;
  hasVerticalCue: boolean;
  edgeDiag: EdgeConsistencyDiagnostic | null;
  reconcileAdj: ReconciliationAdjustment | null;
  extraIconW: number;
  showLabel: boolean;
  labelText: string;
  isTimePreview: boolean;
  hoverTitle: string;
  passagePairCount: number;
  badgeWidth: number;
  hitWidth: number;
  pairKey: string;
  isGhost: boolean;
}

export function buildRenderedEdgeModels(params: {
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  shapeByNodeId: Map<string, NodeShapeDescriptor>;
  activeLocId?: string;
  selectedContainerId?: string | null;
  selectedLocationId?: string | null;
  selectedGhostLocId?: string | null;
  selectedEdgeState: SelectedEdgeState | null;
  selectedBundleEdgeIds: Set<string> | null;
  selectedPairEndpointKey: string | null;
  previewTimePairKeys: ReadonlySet<string>;
  consistencyReport: ConsistencyReport | null;
  reconcilePreview: SpatialTopologyCanvasProps["reconcilePreview"];
  spatialAccessContext?: CampaignSpatialAccessContext | null;
}): RenderedEdgeModel[] {
  const {
    projectedTopology,
    fullMapCoords,
    ghostCoords,
    shapeByNodeId,
    activeLocId,
    selectedContainerId,
    selectedLocationId,
    selectedGhostLocId,
    selectedEdgeState,
    selectedBundleEdgeIds,
    selectedPairEndpointKey,
    previewTimePairKeys,
    consistencyReport,
    reconcilePreview,
    spatialAccessContext = null,
  } = params;
  const focusedId = selectedContainerId || selectedLocationId;

  const buildEdgeRenderItem = (itemParams: {
    edge: RenderedEdgeSource;
    p1: { x: number; y: number } | undefined;
    p2: { x: number; y: number } | undefined;
    shape1: NodeShapeDescriptor;
    shape2: NodeShapeDescriptor;
    isDirect: boolean;
    showLabel: boolean;
    pairKey: string;
    isGhost: boolean;
  }): RenderedEdgeModel | null => {
    const { edge, p1, p2, shape1, shape2, isDirect, showLabel, pairKey, isGhost } =
      itemParams;
      if (!p1 || !p2) return null;
      const clipped = computeEdgeClippedSegment(p1, shape1, p2, shape2);
      const passagePairCount =
        edge.passagePairCount ?? (edge.groupedEdges?.length ?? 0);
      const aggSuffix =
        edge.isAggregated && passagePairCount > 1 ? ` · ${passagePairCount}` : "";
      const edgesInGroup =
        edge.isAggregated && edge.groupedEdges?.length
          ? edge.groupedEdges
          : edge.pairEdges?.length
          ? edge.pairEdges
          : [edge.rawEdge];
      const secretCue = edge.containsUndiscoveredSecretEdge;
      let blockedCue = edge.containsBlockedEdge;
      let accessCueKind: "none" | "blocked" | "accessible" | "branch_unlocked" = blockedCue
        ? "blocked"
        : "none";
      let accessCueLabel: string | null = blockedCue ? "Blocked" : null;
      if (spatialAccessContext) {
        const resolutions = edgesInGroup.map((ge) =>
          resolvePlayerMapEdgeAccess({
            fromLocationId: ge.from_location_id,
            toLocationId: ge.to_location_id,
            baseIsBlocked: Boolean(ge.is_blocked),
            edgeBlockOverrides: spatialAccessContext.edgeBlockOverrides,
            playerItems: spatialAccessContext.playerItems,
            playerBypassLinks: spatialAccessContext.playerBypassBlockedLinks,
            activePartyEscortItems: spatialAccessContext.activePartyEscortItems,
            activePartyEscortBypassLinks:
              spatialAccessContext.activePartyEscortBypassLinks,
          })
        );
        const hasAnyBlocked = resolutions.some((r) => r.status === "blocked");
        const firstAccessible = resolutions.find(
          (r) =>
            r.status === "accessible_item" ||
            r.status === "accessible_clearance" ||
            r.status === "accessible_escort"
        );
        const hasBranchUnlocked = resolutions.some(
          (r) => r.status === "branch_unlocked"
        );
        if (!hasAnyBlocked && firstAccessible) {
          blockedCue = false;
          accessCueKind = "accessible";
          accessCueLabel = firstAccessible.tooltipLabel;
        } else if (!hasAnyBlocked && hasBranchUnlocked) {
          blockedCue = false;
          accessCueKind = "branch_unlocked";
          accessCueLabel = "Branch-Unlocked";
        } else if (hasAnyBlocked) {
          blockedCue = true;
          accessCueKind = "blocked";
          accessCueLabel = firstAccessible
            ? `Blocked (${firstAccessible.tooltipLabel} in reverse)`
            : resolutions.some((r) => r.status !== "blocked")
            ? "Blocked one way"
            : "Blocked";
        } else {
          blockedCue = false;
          accessCueKind = "none";
          accessCueLabel = null;
        }
      }
      const hasLockedCue = edgesInGroup.some(
        (ge) => (ge.distance_mode ?? "flexible") === "locked"
      );
      const hasNonEuclideanCue = edgesInGroup.some(
        (ge) => (ge.distance_mode ?? "flexible") === "non_euclidean"
      );
      const hasVerticalCue = edgesInGroup.some((ge) => Boolean(ge.is_vertical));
      const edgeDiag: EdgeConsistencyDiagnostic | null =
        edgesInGroup
          .map((ge) => consistencyReport?.diagnosticsByEdgeId[ge.id])
          .find(Boolean) ?? null;
      const reconcileAdj: ReconciliationAdjustment | null =
        edgesInGroup
          .map((ge) => reconcilePreview?.byEdgeId[ge.id])
          .find(Boolean) ?? null;
      const iconCount =
        (blockedCue || accessCueKind === "accessible" || accessCueKind === "branch_unlocked" ? 1 : 0) +
        (secretCue ? 1 : 0) +
        (hasNonEuclideanCue ? 1 : 0) +
        (hasLockedCue ? 1 : 0) +
        (hasVerticalCue ? 1 : 0) +
        (edgeDiag ? 1 : 0);
      const extraIconW = iconCount > 0 ? iconCount * 10 + 2 : 0;

      const distanceLabelText = reconcileAdj
        ? `${formatDistanceCompact(reconcileAdj.currentMeters)} → ${formatDistanceCompact(reconcileAdj.proposedMeters)}${aggSuffix}`
        : `${formatDistanceCompact(edge.distance_meters)}${aggSuffix}`;
      const timeDurationText =
        edge.isAggregated &&
        edge.groupedEdges &&
        edge.groupedEdges.length > 1 &&
        passagePairCount > 1
          ? formatBundleTravelDuration(edge.groupedEdges)
          : formatTravelDuration(edge.distance_meters, edge.speed_modifier);
      const timeLabelText = `${timeDurationText}${aggSuffix}`;
      const isTimePreview = previewTimePairKeys.has(pairKey);
      const labelText = isTimePreview ? timeLabelText : distanceLabelText;
      const badgeWidth = computeDistanceBadgeWidth(labelText) + extraIconW;
      const hitWidth = Math.max(
        badgeWidth,
        computeDistanceBadgeWidth(
          isTimePreview ? distanceLabelText : timeLabelText
        ) + extraIconW
      );

      const isSelected = (() => {
        if (!selectedEdgeState) return false;
        if (selectedEdgeState.kind === "bundle" && selectedBundleEdgeIds) {
          return (
            selectedBundleEdgeIds.has(edge.rawEdge.id) ||
            Boolean(edge.groupedEdges?.some((ge) => selectedBundleEdgeIds.has(ge.id)))
          );
        }
        if (selectedEdgeState.kind === "pair") {
          if (
            edge.rawEdge.id === selectedEdgeState.edgeId ||
            edge.groupedEdges?.some((ge) => ge.id === selectedEdgeState.edgeId)
          ) {
            return true;
          }
          if (
            !edge.isAggregated &&
            selectedPairEndpointKey &&
            canonicalEdgePairKey(
              edge.rawEdge.from_location_id,
              edge.rawEdge.to_location_id
            ) === selectedPairEndpointKey
          ) {
            return true;
          }
        }
        return false;
      })();

      const singleTravelPhrase = formatExitTravelPhrase(
        edge.distance_meters,
        edge.speed_modifier,
        edge.travel_mode
      );
      const statusCues: string[] = [];
      if (hasLockedCue) statusCues.push("Locked Distance");
      if (hasNonEuclideanCue) statusCues.push("Non-Euclidean");
      if (hasVerticalCue) statusCues.push("Vertical");
      if (accessCueLabel) statusCues.push(accessCueLabel);
      if (secretCue) statusCues.push("Secret · Hidden");
      else if (edge.is_secret) statusCues.push("Secret · Discovered");
      if (edgeDiag) statusCues.push(edgeDiag.message);
      if (edge.containsObstacles && !edge.isAggregated && edge.obstacles.length > 0) {
        statusCues.push(`Obstacles: ${edge.obstacles.join(", ")}`);
      }
      const statusPart = statusCues.length > 0 ? ` · ${statusCues.join(" · ")}` : "";
      const speedPart =
        !edge.isAggregated && Math.abs((edge.speed_modifier ?? 1) - 1) > 0.01
          ? ` (${edge.speed_modifier}×)`
          : "";
      const hoverTitle =
        edge.isAggregated && edge.groupedEdges && edge.groupedEdges.length > 1
          ? `${
              passagePairCount > 1 ? `${passagePairCount} boundary passages (` : "("
            }${formatDistanceCompact(edge.distance_meters)} · ${timeDurationText}${statusPart}): ${edge.groupedEdges
              .map((ge) => ge.direction_label)
              .join(" · ")} — click to inspect`
          : `${edge.direction_label} (${formatDistanceCompact(edge.distance_meters)} · ${singleTravelPhrase}${speedPart}${statusPart}) — click to inspect`;

      return {
        edge,
        clipped,
        isDirect,
        isSelected,
        blockedCue,
        accessCueKind,
        secretCue,
        hasLockedCue,
        hasNonEuclideanCue,
        hasVerticalCue,
        edgeDiag,
        reconcileAdj,
        extraIconW,
        showLabel,
        labelText,
        isTimePreview,
        hoverTitle,
        passagePairCount,
        badgeWidth,
        hitWidth,
        pairKey,
        isGhost,
      };
    };

  const normalItems = projectedTopology.projectedEdges.map((edge) => {
    const isDirect =
      edge.sourceNodeId === activeLocId ||
      edge.targetNodeId === activeLocId ||
      edge.sourceNodeId === focusedId ||
      edge.targetNodeId === focusedId;
    const showLabel =
      edge.sourceNodeId <= edge.targetNodeId ||
      !projectedTopology.projectedEdges.some(
        (o) =>
          o.sourceNodeId === edge.targetNodeId &&
          o.targetNodeId === edge.sourceNodeId
      );
    const reciprocal = !edge.isAggregated
      ? projectedTopology.projectedEdges.find(
          (o) =>
            !o.isAggregated &&
            o.sourceNodeId === edge.targetNodeId &&
            o.targetNodeId === edge.sourceNodeId
        )
      : undefined;
    const bundle = edge.isAggregated
      ? resolveBidirectionalProjectedBundle(edge, projectedTopology.projectedEdges)
      : null;
    const effectiveEdge = bundle
      ? {
          ...edge,
          distance_meters: bundle.minDistanceMeters,
          maxDistanceMeters: bundle.maxDistanceMeters,
          containsBlockedEdge: bundle.containsBlockedEdge,
          containsUndiscoveredSecretEdge: bundle.containsUndiscoveredSecretEdge,
          containsObstacles: bundle.containsObstacles,
          groupedEdges: bundle.allEdges,
          passagePairCount: bundle.passagePairCount,
        }
      : reciprocal
      ? {
          ...edge,
          containsBlockedEdge: edge.containsBlockedEdge || reciprocal.containsBlockedEdge,
          containsObstacles: edge.containsObstacles || reciprocal.containsObstacles,
          pairEdges: [edge.rawEdge, reciprocal.rawEdge],
        }
      : edge;
    return buildEdgeRenderItem({
      edge: effectiveEdge,
      p1: fullMapCoords[edge.sourceNodeId],
      p2: fullMapCoords[edge.targetNodeId],
      shape1: shapeByNodeId.get(edge.sourceNodeId) ?? { kind: "location" },
      shape2: shapeByNodeId.get(edge.targetNodeId) ?? { kind: "location" },
      isDirect,
      showLabel,
      pairKey: [edge.sourceNodeId, edge.targetNodeId].sort().join("<->"),
      isGhost: false,
    });
  });

  const ghostItems = projectedTopology.ghostEdges.map((ge) => {
    const isOutgoing = ge.sourceNodeId === ge.portalLocationId;
    const p1 = isOutgoing
      ? fullMapCoords[ge.sourceNodeId]
      : ghostCoords[ge.externalLocationId];
    const p2 = isOutgoing
      ? ghostCoords[ge.externalLocationId]
      : fullMapCoords[ge.targetNodeId];
    const shape1: NodeShapeDescriptor = isOutgoing
      ? shapeByNodeId.get(ge.sourceNodeId) ?? { kind: "location" }
      : { kind: "ghost" };
    const shape2: NodeShapeDescriptor = isOutgoing
      ? { kind: "ghost" }
      : shapeByNodeId.get(ge.targetNodeId) ?? { kind: "location" };
    const showLabel =
      ge.sourceNodeId <= ge.targetNodeId ||
      !projectedTopology.ghostEdges.some(
        (o) =>
          o.sourceNodeId === ge.targetNodeId &&
          o.targetNodeId === ge.sourceNodeId
      );
    const isDirect =
      ge.portalLocationId === activeLocId ||
      ge.portalLocationId === focusedId ||
      ge.externalLocationId === selectedGhostLocId;

    const recGhost = projectedTopology.ghostEdges.find(
      (o) => o.sourceNodeId === ge.targetNodeId && o.targetNodeId === ge.sourceNodeId
    );
    return buildEdgeRenderItem({
      edge: {
        ...ge,
        isAggregated: false,
        containsBlockedEdge: ge.is_blocked || Boolean(recGhost?.is_blocked),
        containsUndiscoveredSecretEdge: ge.isUndiscoveredSecret,
        containsObstacles: (ge.obstacles?.length ?? 0) > 0,
        pairEdges: recGhost ? [ge.rawEdge, recGhost.rawEdge] : [ge.rawEdge],
      },
      p1,
      p2,
      shape1,
      shape2,
      isDirect,
      showLabel,
      pairKey: `ghost:${[ge.portalLocationId, ge.externalLocationId].sort().join("<->")}`,
      isGhost: true,
    });
  });

  return [...normalItems, ...ghostItems].filter(
    (item): item is RenderedEdgeModel => item !== null
  );
}

export interface ActiveInlineEdgeState {
  edgeId: string;
  midX: number;
  midY: number;
  value: string;
  fallbackMeters: number;
  speedModifier: number;
  pairKey: string | null;
}

export function computeInlineEdgeOverlayState(params: {
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  renderedEdges: RenderedEdgeModel[];
  svgEl: SVGSVGElement | null;
  wrapEl: HTMLElement | null;
  viewportEl: SVGGElement | null;
  pan: { x: number; y: number };
  zoom: number;
  viewBox: MapViewBox;
}): {
  activeInlineEdge: ActiveInlineEdgeState | null;
  clampedOverlayPos: { left: number; top: number } | null;
  activeInlinePreviewMeters: number;
  inlineDecStep: number;
  inlineIncStep: number;
} {
  const {
    inlineEdgeEdit,
    renderedEdges,
    svgEl,
    wrapEl,
    viewportEl,
    pan,
    zoom,
    viewBox,
  } = params;
  const activeInlineEdge: ActiveInlineEdgeState | null = inlineEdgeEdit
    ? (() => {
        const match = renderedEdges.find(
          (re) =>
            re.edge.rawEdge.id === inlineEdgeEdit.edgeId ||
            re.edge.groupedEdges?.some((ge) => ge.id === inlineEdgeEdit.edgeId)
        );
        return {
          ...inlineEdgeEdit,
          midX: match ? match.clipped.midX : inlineEdgeEdit.midX,
          midY: match ? match.clipped.midY : inlineEdgeEdit.midY,
          fallbackMeters: match
            ? match.edge.distance_meters
            : DEFAULT_FALLBACK_DISTANCE_METERS,
          speedModifier: match?.edge.speed_modifier ?? 1,
          pairKey: match?.pairKey ?? null,
        };
      })()
    : null;
  const inlineOverlayPoint = activeInlineEdge
    ? worldPointToWrapperPoint(
        activeInlineEdge.midX,
        activeInlineEdge.midY,
        svgEl,
        wrapEl,
        viewportEl,
        pan,
        zoom,
        viewBox
      )
    : null;
  const wrapRectForClamp = wrapEl?.getBoundingClientRect();
  const clampedOverlayPos =
    inlineOverlayPoint && wrapRectForClamp && wrapRectForClamp.width > 180
      ? {
          left: Math.max(86, Math.min(wrapRectForClamp.width - 86, inlineOverlayPoint.x)),
          top: Math.max(20, Math.min(wrapRectForClamp.height - 20, inlineOverlayPoint.y)),
        }
      : inlineOverlayPoint
      ? { left: inlineOverlayPoint.x, top: inlineOverlayPoint.y }
      : null;

  const parsedInlineMeters = activeInlineEdge
    ? parseCommittedEdgeDistance(activeInlineEdge.value)
    : null;
  const activeInlinePreviewMeters =
    parsedInlineMeters ??
    activeInlineEdge?.fallbackMeters ??
    DEFAULT_FALLBACK_DISTANCE_METERS;

  return {
    activeInlineEdge,
    clampedOverlayPos,
    activeInlinePreviewMeters,
    inlineDecStep: getAdaptiveDistanceStep(Math.max(1, activeInlinePreviewMeters - 1)),
    inlineIncStep: getAdaptiveDistanceStep(activeInlinePreviewMeters),
  };
}

export function deriveCanvasLookupState(params: {
  projectedTopology: ProjectedDepthTopology;
  workingEdges: LocationEdge[];
  locationMap?: Map<string, LocationNode>;
  selectedEdgeState: SelectedEdgeState | null;
  portReassignDrag: PortReassignDragState | null;
  armedTouchPort: ArmedTouchPortState | null;
  hoveredPort: HoveredPortState | null;
}) {
  const {
    projectedTopology,
    workingEdges,
    locationMap,
    selectedEdgeState,
    portReassignDrag,
    armedTouchPort,
    hoveredPort,
  } = params;

  const effectiveLocationMap =
    locationMap ??
    (() => {
      const map = new Map<string, LocationNode>();
      for (const loc of projectedTopology.visibleLocations) {
        map.set(loc.id, loc);
      }
      for (const ghost of projectedTopology.ghostExternalNodes) {
        map.set(ghost.destination.id, ghost.destination);
      }
      return map;
    })();

  const outgoingEdgeByLocSlot = new Map<string, LocationEdge[]>();
  for (const edge of workingEdges) {
    if (!edge.compass_direction) continue;
    const key = `${edge.from_location_id}:${edge.compass_direction}`;
    const bucket = outgoingEdgeByLocSlot.get(key);
    if (bucket) {
      bucket.push(edge);
    } else {
      outgoingEdgeByLocSlot.set(key, [edge]);
    }
  }
  for (const [key, bucket] of outgoingEdgeByLocSlot.entries()) {
    if (bucket.length > 1) {
      outgoingEdgeByLocSlot.set(
        key,
        bucket.toSorted((a, b) => {
          const na = effectiveLocationMap.get(a.to_location_id)?.name ?? a.to_location_id;
          const nb = effectiveLocationMap.get(b.to_location_id)?.name ?? b.to_location_id;
          return na.localeCompare(nb) || a.id.localeCompare(b.id);
        })
      );
    }
  }

  const target = portReassignDrag
    ? { locationId: portReassignDrag.locationId, slot: portReassignDrag.fromSlot }
    : armedTouchPort
    ? { locationId: armedTouchPort.locationId, slot: armedTouchPort.slot }
    : hoveredPort;
  const activePortPreview = target
    ? resolvePortConnectionPreview({
        locationId: target.locationId,
        slot: target.slot,
        edges: workingEdges,
        projectedTopology,
        locationMap: effectiveLocationMap,
      })
    : null;

  const shapeByNodeId = new Map<string, NodeShapeDescriptor>();
  for (const sn of projectedTopology.visibleSupernodes) {
    shapeByNodeId.set(sn.container.id, { kind: "container" });
  }
  for (const loc of projectedTopology.visibleLocations) {
    shapeByNodeId.set(loc.id, { kind: "location" });
  }

  const selectedBundleEdgeIds =
    selectedEdgeState?.kind === "bundle" ? new Set(selectedEdgeState.edgeIds) : null;

  let selectedPairEndpointKey: string | null = null;
  if (selectedEdgeState?.kind === "pair") {
    for (const pe of projectedTopology.projectedEdges) {
      if (
        pe.rawEdge.id === selectedEdgeState.edgeId ||
        pe.groupedEdges?.some((ge) => ge.id === selectedEdgeState.edgeId)
      ) {
        selectedPairEndpointKey = canonicalEdgePairKey(
          pe.rawEdge.from_location_id,
          pe.rawEdge.to_location_id
        );
        break;
      }
    }
    if (!selectedPairEndpointKey) {
      for (const ge of projectedTopology.ghostEdges) {
        if (ge.rawEdge.id === selectedEdgeState.edgeId) {
          selectedPairEndpointKey = canonicalEdgePairKey(
            ge.rawEdge.from_location_id,
            ge.rawEdge.to_location_id
          );
          break;
        }
      }
    }
  }

  return {
    effectiveLocationMap,
    outgoingEdgeByLocSlot,
    activePortPreview,
    shapeByNodeId,
    selectedBundleEdgeIds,
    selectedPairEndpointKey,
  };
}
