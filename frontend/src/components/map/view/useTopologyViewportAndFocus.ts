import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import type {
  ExternalMapFocusHighlight,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MapExternalFocusRequest,
} from "../../../types";
import { getViewportTier } from "../../../utils/campaignLayout";
import { canonicalLocationPairKey } from "../../../utils/mapPresence";
import type { MapSearchMatch } from "../mapSearch";
import type { MapContextMenuState } from "../MapDialogs";
import {
  resolveBundleLinkPairs,
  resolveLinkPairForInspector,
  type SelectedEdgeState,
} from "../topologyProjection";
import type {
  AutoLayoutPreviewState,
  PendingSaveSelectionSnapshot,
  ReconcilePreviewState,
} from "./useTopologyViewProjections";

export interface UseTopologyViewportAndFocusParams {
  mode: "campaign" | "editor";
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  currentContainerId: string | null;
  setCurrentContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedLocId: string | null;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedContainerId: string | null;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedGhostLocId: string | null;
  setSelectedGhostLocId: React.Dispatch<React.SetStateAction<string | null>>;
  selectedEdgeState: SelectedEdgeState | null;
  setSelectedEdgeState: React.Dispatch<React.SetStateAction<SelectedEdgeState | null>>;
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  setContextMenu: React.Dispatch<React.SetStateAction<MapContextMenuState | null>>;
  setAutoLayoutPreview: React.Dispatch<
    React.SetStateAction<AutoLayoutPreviewState | null>
  >;
  setReconcilePreview: React.Dispatch<
    React.SetStateAction<ReconcilePreviewState | null>
  >;
  setIsConsistencyPanelOpen: React.Dispatch<React.SetStateAction<boolean>>;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  containerMap: Map<string, LocationContainer>;
  locationMap: Map<string, LocationNode>;
  selectedContainer: LocationContainer | null;
  selectedLocation: LocationNode | null;
  activeLoc: LocationNode | undefined;
  reachabilityReport: { unreachableIds: string[] };
  externalFocusRequest: MapExternalFocusRequest | null;
  projectedLocationVisibleNodeId?: Record<string, string>;
  setExternalFocusHighlight?: React.Dispatch<
    React.SetStateAction<ExternalMapFocusHighlight | null>
  >;
  effectiveMutatingLocked: boolean;
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
  setPan: React.Dispatch<React.SetStateAction<{ x: number; y: number }>>;
  pendingSaveSelectionRef: React.MutableRefObject<PendingSaveSelectionSnapshot | null>;
  patchContainer: (contId: string, patch: Partial<LocationContainer>, pushUndo?: boolean) => void;
}

export type PendingCenterTarget =
  | { kind: "node"; id: string; nonce: number }
  | { kind: "midpoint"; fromId: string; toId: string; nonce: number };

export interface ResolvedExternalFocusAction {
  targetContainerId: string | null;
  selectedLocId: string | null;
  selectedContainerId: string | null;
  selectedGhostLocId: string | null;
  selectedEdgeState: SelectedEdgeState | null;
  immediatePan: { x: number; y: number } | null;
  pendingCenter:
    | { kind: "node"; id: string }
    | { kind: "midpoint"; fromId: string; toId: string }
    | null;
  highlight: ExternalMapFocusHighlight | null;
}

function resolveChildContainerUnderScope(
  containerId: string | null | undefined,
  scopeContainerId: string | null,
  containerMap: ReadonlyMap<string, LocationContainer>
): string | null {
  if (!containerId || !containerMap.has(containerId)) return null;
  const seen = new Set<string>();
  let curr: string | null | undefined = containerId;
  while (curr && containerMap.has(curr) && !seen.has(curr)) {
    seen.add(curr);
    const parent: string | null =
      containerMap.get(curr)?.parent_container_id ?? null;
    if (parent === scopeContainerId) return curr;
    curr = parent;
  }
  return null;
}

export function resolveExternalFocusAction(
  request: MapExternalFocusRequest,
  ctx: {
    locationMap: ReadonlyMap<string, LocationNode>;
    containerMap: ReadonlyMap<string, LocationContainer>;
    workingEdges: readonly LocationEdge[];
    currentContainerId: string | null;
    fullMapCoords: Record<string, { x: number; y: number }>;
    ghostCoords: Record<string, { x: number; y: number }>;
    projectedLocationVisibleNodeId?: Record<string, string>;
  }
): ResolvedExternalFocusAction | null {
  const {
    locationMap,
    containerMap,
    workingEdges,
    currentContainerId,
    fullMapCoords,
    ghostCoords,
    projectedLocationVisibleNodeId,
  } = ctx;

  if (request.kind === "location") {
    const targetLoc = locationMap.get(request.id);
    if (!targetLoc) return null;
    const targetScopeId =
      targetLoc.container_id && containerMap.has(targetLoc.container_id)
        ? targetLoc.container_id
        : null;
    const highlight: ExternalMapFocusHighlight | null =
      request.highlightCharacterId
        ? {
            kind: "location",
            id: targetLoc.id,
            characterId: request.highlightCharacterId,
          }
        : null;
    let immediatePan: { x: number; y: number } | null = null;
    let pendingCenter: { kind: "node"; id: string } | null = null;
    if (targetScopeId === currentContainerId && fullMapCoords[targetLoc.id]) {
      const pt = fullMapCoords[targetLoc.id];
      immediatePan = { x: pt.x === 0 ? 0 : -pt.x, y: pt.y === 0 ? 0 : -pt.y };
    } else if (
      typeof targetLoc.ui_x === "number" &&
      Number.isFinite(targetLoc.ui_x) &&
      typeof targetLoc.ui_y === "number" &&
      Number.isFinite(targetLoc.ui_y)
    ) {
      immediatePan = {
        x: targetLoc.ui_x === 0 ? 0 : -targetLoc.ui_x,
        y: targetLoc.ui_y === 0 ? 0 : -targetLoc.ui_y,
      };
    } else {
      pendingCenter = { kind: "node", id: targetLoc.id };
    }
    return {
      targetContainerId: targetScopeId,
      selectedLocId: targetLoc.id,
      selectedContainerId: null,
      selectedGhostLocId: null,
      selectedEdgeState: null,
      immediatePan,
      pendingCenter,
      highlight,
    };
  }

  if (request.kind === "container") {
    const targetCont = containerMap.get(request.id);
    if (!targetCont) return null;
    const targetScopeId =
      targetCont.parent_container_id &&
      containerMap.has(targetCont.parent_container_id)
        ? targetCont.parent_container_id
        : null;
    let immediatePan: { x: number; y: number } | null = null;
    let pendingCenter: { kind: "node"; id: string } | null = null;
    if (
      typeof targetCont.ui_x === "number" &&
      Number.isFinite(targetCont.ui_x) &&
      typeof targetCont.ui_y === "number" &&
      Number.isFinite(targetCont.ui_y)
    ) {
      immediatePan = {
        x: targetCont.ui_x === 0 ? 0 : -targetCont.ui_x,
        y: targetCont.ui_y === 0 ? 0 : -targetCont.ui_y,
      };
    } else {
      pendingCenter = { kind: "node", id: targetCont.id };
    }
    return {
      targetContainerId: targetScopeId,
      selectedLocId: null,
      selectedContainerId: targetCont.id,
      selectedGhostLocId: null,
      selectedEdgeState: null,
      immediatePan,
      pendingCenter,
      highlight: null,
    };
  }

  // request.kind === "transit"
  const fromLoc = locationMap.get(request.fromLocationId);
  const toLoc = locationMap.get(request.toLocationId);
  if (!fromLoc && !toLoc) return null;
  const targetScopeId =
    fromLoc?.container_id && containerMap.has(fromLoc.container_id)
      ? fromLoc.container_id
      : null;

  const matchingEdge =
    (request.edgeId
      ? workingEdges.find((e) => e.id === request.edgeId)
      : undefined) ??
    workingEdges.find(
      (e) =>
        e.from_location_id === request.fromLocationId &&
        e.to_location_id === request.toLocationId
    ) ??
    workingEdges.find(
      (e) =>
        e.from_location_id === request.toLocationId &&
        e.to_location_id === request.fromLocationId
    );

  // Resolve projected visible target endpoint inside `targetScopeId`
  const toContId =
    toLoc?.container_id && containerMap.has(toLoc.container_id)
      ? toLoc.container_id
      : null;
  let projectedToNodeId = request.toLocationId;
  if (targetScopeId === currentContainerId && projectedLocationVisibleNodeId?.[request.toLocationId]) {
    projectedToNodeId = projectedLocationVisibleNodeId[request.toLocationId];
  } else if (toContId !== targetScopeId) {
    const childSup = resolveChildContainerUnderScope(
      toContId,
      targetScopeId,
      containerMap
    );
    if (childSup) {
      projectedToNodeId = childSup;
    }
  }
  const pairKey = canonicalLocationPairKey(
    request.fromLocationId,
    projectedToNodeId
  );

  let immediatePan: { x: number; y: number } | null = null;
  let pendingCenter: { kind: "midpoint"; fromId: string; toId: string } | null =
    null;

  if (targetScopeId === currentContainerId) {
    const p1 =
      fullMapCoords[request.fromLocationId] ??
      ghostCoords[request.fromLocationId];
    const p2 =
      fullMapCoords[projectedToNodeId] ??
      fullMapCoords[request.toLocationId] ??
      ghostCoords[request.toLocationId];
    if (p1 && p2) {
      const mx = (p1.x + p2.x) / 2;
      const my = (p1.y + p2.y) / 2;
      immediatePan = { x: mx === 0 ? 0 : -mx, y: my === 0 ? 0 : -my };
    } else {
      pendingCenter = {
        kind: "midpoint",
        fromId: request.fromLocationId,
        toId: request.toLocationId,
      };
    }
  } else {
    pendingCenter = {
      kind: "midpoint",
      fromId: request.fromLocationId,
      toId: request.toLocationId,
    };
  }

  return {
    targetContainerId: targetScopeId,
    selectedLocId: null,
    selectedContainerId: null,
    selectedGhostLocId: null,
    selectedEdgeState: matchingEdge
      ? { kind: "pair", edgeId: matchingEdge.id }
      : null,
    immediatePan,
    pendingCenter,
    highlight: {
      kind: "transit",
      pairKey,
      characterId: request.highlightCharacterId,
    },
  };
}

export function useTopologyViewportAndFocus({
  workingContainers,
  workingLocations,
  workingEdges,
  currentContainerId,
  setCurrentContainerId,
  selectedLocId,
  setSelectedLocId,
  selectedContainerId,
  setSelectedContainerId,
  selectedGhostLocId,
  setSelectedGhostLocId,
  selectedEdgeState,
  setSelectedEdgeState,
  inlineEdgeEdit,
  setInlineEdgeEdit,
  setContextMenu,
  setAutoLayoutPreview,
  setReconcilePreview,
  setIsConsistencyPanelOpen,
  fullMapCoords,
  ghostCoords,
  containerMap,
  locationMap,
  selectedContainer,
  selectedLocation,
  activeLoc,
  reachabilityReport,
  externalFocusRequest,
  projectedLocationVisibleNodeId,
  setExternalFocusHighlight,
  effectiveMutatingLocked,
  zoom,
  setZoom,
  setPan,
  pendingSaveSelectionRef,
  patchContainer,
}: UseTopologyViewportAndFocusParams) {
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() =>
    typeof window !== "undefined"
      ? getViewportTier(window.innerWidth) === "mobile"
      : false
  );
  const [isMobileSheetExpanded, setIsMobileSheetExpanded] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleResize = () => {
      const mobile = getViewportTier(window.innerWidth) === "mobile";
      setIsMobileViewport(mobile);
      if (!mobile) {
        setIsMobileSheetExpanded(false);
      }
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  useEffect(() => {
    if (
      currentContainerId &&
      !workingContainers.some((c) => c.id === currentContainerId)
    ) {
      const snap = pendingSaveSelectionRef.current?.currentCont;
      const matched = snap
        ? workingContainers.find(
            (c) =>
              c.name === snap.name &&
              c.depth === snap.depth &&
              (c.parent_container_id ?? null) === snap.parent_container_id
          )
        : undefined;
      setCurrentContainerId(matched ? matched.id : null);
    }
  }, [workingContainers, currentContainerId, pendingSaveSelectionRef, setCurrentContainerId]);

  useEffect(() => {
    if (
      selectedContainerId &&
      !workingContainers.some((c) => c.id === selectedContainerId)
    ) {
      const snap = pendingSaveSelectionRef.current?.selectedCont;
      const matched = snap
        ? workingContainers.find(
            (c) =>
              c.name === snap.name &&
              c.depth === snap.depth &&
              (c.parent_container_id ?? null) === snap.parent_container_id
          )
        : undefined;
      setSelectedContainerId(matched ? matched.id : null);
    }
  }, [workingContainers, selectedContainerId, pendingSaveSelectionRef, setSelectedContainerId]);

  useEffect(() => {
    if (
      selectedLocId &&
      !workingLocations.some((l) => l.id === selectedLocId)
    ) {
      const snap = pendingSaveSelectionRef.current?.selectedLoc;
      const matched = snap
        ? workingLocations.find(
            (l) =>
              l.name === snap.name &&
              (l.container_id ?? null) === snap.container_id
          )
        : undefined;
      setSelectedLocId(matched ? matched.id : null);
    }
  }, [workingLocations, selectedLocId, pendingSaveSelectionRef, setSelectedLocId]);

  useEffect(() => {
    if (
      inlineEdgeEdit &&
      !workingEdges.some((e) => e.id === inlineEdgeEdit.edgeId)
    ) {
      setInlineEdgeEdit(null);
    }
  }, [workingEdges, inlineEdgeEdit, setInlineEdgeEdit]);

  useEffect(() => {
    if (selectedLocId || selectedContainerId || selectedGhostLocId) {
      setSelectedEdgeState(null);
    }
  }, [selectedLocId, selectedContainerId, selectedGhostLocId, setSelectedEdgeState]);

  useEffect(() => {
    if (!selectedEdgeState) return;
    if (selectedEdgeState.kind === "pair") {
      if (!resolveLinkPairForInspector(selectedEdgeState.edgeId, workingEdges)) {
        setSelectedEdgeState(null);
      } else if (selectedEdgeState.returnBundleEdgeIds) {
        const nextPairs = resolveBundleLinkPairs(
          selectedEdgeState.returnBundleEdgeIds,
          workingEdges
        );
        if (nextPairs.length <= 1) {
          setSelectedEdgeState({ kind: "pair", edgeId: selectedEdgeState.edgeId });
        }
      }
      return;
    }
    const nextPairs = resolveBundleLinkPairs(
      selectedEdgeState.edgeIds,
      workingEdges
    );
    if (nextPairs.length === 0) {
      setSelectedEdgeState(null);
    } else if (nextPairs.length === 1) {
      setSelectedEdgeState({ kind: "pair", edgeId: nextPairs[0].primary.id });
    }
  }, [workingEdges, selectedEdgeState, setSelectedEdgeState]);

  const [pendingCenterTarget, setPendingCenterTarget] =
    useState<PendingCenterTarget | null>(null);
  const centerNonceRef = useRef(0);

  useEffect(() => {
    if (!pendingCenterTarget) return;
    if (pendingCenterTarget.kind === "node") {
      const pt = fullMapCoords[pendingCenterTarget.id];
      if (!pt) return;
      setPan({
        x: pt.x === 0 ? 0 : -pt.x,
        y: pt.y === 0 ? 0 : -pt.y,
      });
      setPendingCenterTarget(null);
      return;
    }
    const resolvePt = (id: string) => {
      if (fullMapCoords[id]) return fullMapCoords[id];
      if (ghostCoords[id]) return ghostCoords[id];
      const vis = projectedLocationVisibleNodeId?.[id];
      return vis ? fullMapCoords[vis] : undefined;
    };
    const p1 = resolvePt(pendingCenterTarget.fromId);
    const p2 = resolvePt(pendingCenterTarget.toId);
    if (!p1 || !p2) return;
    const mx = (p1.x + p2.x) / 2;
    const my = (p1.y + p2.y) / 2;
    setPan({
      x: mx === 0 ? 0 : -mx,
      y: my === 0 ? 0 : -my,
    });
    setPendingCenterTarget(null);
  }, [pendingCenterTarget, fullMapCoords, ghostCoords, projectedLocationVisibleNodeId, setPan]);

  const drillIntoContainer = useCallback((contId: string | null) => {
    setExternalFocusHighlight?.(null);
    setAutoLayoutPreview(null);
    setReconcilePreview(null);
    setIsConsistencyPanelOpen(false);
    setPendingCenterTarget(null);
    setCurrentContainerId(contId);
    setSelectedContainerId(null);
    setSelectedGhostLocId(null);
    setSelectedEdgeState(null);
    setContextMenu(null);
    setInlineEdgeEdit(null);
    setPan({ x: 0, y: 0 });
    setZoom(1);
  }, [
    setAutoLayoutPreview, setContextMenu, setCurrentContainerId, setExternalFocusHighlight,
    setInlineEdgeEdit, setIsConsistencyPanelOpen, setPan, setReconcilePreview,
    setSelectedContainerId, setSelectedEdgeState, setSelectedGhostLocId, setZoom,
  ]);

  const handleJumpToContainer = useCallback(
    (targetContainerId: string | null, focusLocId?: string) => {
      setExternalFocusHighlight?.(null);
      setAutoLayoutPreview(null);
      setReconcilePreview(null);
      setIsConsistencyPanelOpen(false);
      setCurrentContainerId(targetContainerId);
      setSelectedContainerId(null);
      setSelectedGhostLocId(null);
      setSelectedEdgeState(null);
      setSelectedLocId(focusLocId ?? null);
      setContextMenu(null);
      setInlineEdgeEdit(null);
      setZoom(1);
      if (!focusLocId) {
        setPendingCenterTarget(null);
        setPan({ x: 0, y: 0 });
        return;
      }
      if (targetContainerId === currentContainerId && fullMapCoords[focusLocId]) {
        const pt = fullMapCoords[focusLocId];
        setPendingCenterTarget(null);
        setPan({
          x: pt.x === 0 ? 0 : -pt.x,
          y: pt.y === 0 ? 0 : -pt.y,
        });
        return;
      }
      const targetLoc = locationMap.get(focusLocId);
      if (
        targetLoc &&
        typeof targetLoc.ui_x === "number" &&
        Number.isFinite(targetLoc.ui_x) &&
        typeof targetLoc.ui_y === "number" &&
        Number.isFinite(targetLoc.ui_y)
      ) {
        setPendingCenterTarget(null);
        setPan({
          x: targetLoc.ui_x === 0 ? 0 : -targetLoc.ui_x,
          y: targetLoc.ui_y === 0 ? 0 : -targetLoc.ui_y,
        });
      } else {
        setPan({ x: 0, y: 0 });
        setPendingCenterTarget({
          kind: "node",
          id: focusLocId,
          nonce: ++centerNonceRef.current,
        });
      }
    },
    [
      currentContainerId, fullMapCoords, locationMap, setAutoLayoutPreview, setContextMenu,
      setCurrentContainerId, setExternalFocusHighlight, setInlineEdgeEdit,
      setIsConsistencyPanelOpen, setPan, setReconcilePreview, setSelectedContainerId,
      setSelectedEdgeState, setSelectedGhostLocId, setSelectedLocId, setZoom,
    ]
  );

  const handleFocusSearchResult = useCallback(
    (match: MapSearchMatch) => {
      setExternalFocusHighlight?.(null);
      if (match.kind === "container") {
        if (!containerMap.has(match.id)) return;
        setSelectedLocId(null);
        drillIntoContainer(match.id);
        return;
      }
      const targetLoc = locationMap.get(match.id);
      if (!targetLoc) return;
      const targetScopeId =
        targetLoc.container_id && containerMap.has(targetLoc.container_id)
          ? targetLoc.container_id
          : null;
      handleJumpToContainer(targetScopeId, targetLoc.id);
    },
    [
      containerMap,
      locationMap,
      drillIntoContainer,
      handleJumpToContainer,
      setExternalFocusHighlight,
      setSelectedLocId,
    ]
  );

  const handleCenter = useCallback(() => {
    if (zoom < 0.6 || zoom > 2.2) {
      setZoom(1);
    }

    if (selectedGhostLocId && ghostCoords[selectedGhostLocId]) {
      const pt = ghostCoords[selectedGhostLocId];
      setPan({ x: -pt.x, y: -pt.y });
      return;
    }

    const directTargetId =
      selectedContainer?.id || selectedLocation?.id || activeLoc?.id;
    if (directTargetId && fullMapCoords[directTargetId]) {
      const pt = fullMapCoords[directTargetId];
      setPan({ x: -pt.x, y: -pt.y });
      return;
    }

    // Walk activeLoc's ancestor containers to see if a supernode is visible in the current view
    if (activeLoc) {
      let ancId = activeLoc.container_id ?? null;
      const seen = new Set<string>();
      while (ancId && !seen.has(ancId)) {
        seen.add(ancId);
        if (fullMapCoords[ancId]) {
          const pt = fullMapCoords[ancId];
          setPan({ x: -pt.x, y: -pt.y });
          return;
        }
        ancId = containerMap.get(ancId)?.parent_container_id ?? null;
      }
      // Active location is in another container branch -> jump to it
      handleJumpToContainer(activeLoc.container_id ?? null, activeLoc.id);
      return;
    }

    setPan({ x: 0, y: 0 });
  }, [
    zoom,
    selectedGhostLocId,
    ghostCoords,
    selectedContainer,
    selectedLocation,
    activeLoc,
    fullMapCoords,
    containerMap,
    handleJumpToContainer,
    setPan,
    setZoom,
  ]);

  const handleFocusInvalid = useCallback(() => {
    const firstId = reachabilityReport.unreachableIds[0];
    if (!firstId) return;
    const loc = locationMap.get(firstId);
    if (!loc) return;
    setExternalFocusHighlight?.(null);
    if ((loc.container_id ?? null) !== currentContainerId) {
      setCurrentContainerId(loc.container_id ?? null);
    }
    setSelectedContainerId(null);
    setSelectedGhostLocId(null);
    setSelectedEdgeState(null);
    setSelectedLocId(loc.id);
  }, [
    reachabilityReport.unreachableIds, locationMap, currentContainerId,
    setCurrentContainerId, setExternalFocusHighlight, setSelectedContainerId,
    setSelectedEdgeState, setSelectedGhostLocId, setSelectedLocId,
  ]);

  const lastExternalFocusNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!externalFocusRequest) return;
    if (lastExternalFocusNonceRef.current === externalFocusRequest.nonce) return;
    lastExternalFocusNonceRef.current = externalFocusRequest.nonce;

    const action = resolveExternalFocusAction(externalFocusRequest, {
      locationMap,
      containerMap,
      workingEdges,
      currentContainerId,
      fullMapCoords,
      ghostCoords,
      projectedLocationVisibleNodeId,
    });
    if (!action) return;

    setAutoLayoutPreview(null);
    setReconcilePreview(null);
    setIsConsistencyPanelOpen(false);
    setContextMenu(null);
    setInlineEdgeEdit(null);
    setZoom(1);
    setCurrentContainerId(action.targetContainerId);
    setSelectedLocId(action.selectedLocId);
    setSelectedContainerId(action.selectedContainerId);
    setSelectedGhostLocId(action.selectedGhostLocId);
    setSelectedEdgeState(action.selectedEdgeState);
    setExternalFocusHighlight?.(action.highlight);
    if (action.immediatePan) {
      setPendingCenterTarget(null);
      setPan(action.immediatePan);
    } else if (action.pendingCenter) {
      setPan({ x: 0, y: 0 });
      setPendingCenterTarget({
        ...action.pendingCenter,
        nonce: ++centerNonceRef.current,
      });
    }
  }, [
    externalFocusRequest, locationMap, containerMap, workingEdges, currentContainerId,
    fullMapCoords, ghostCoords, projectedLocationVisibleNodeId,
    setAutoLayoutPreview, setContextMenu, setCurrentContainerId, setExternalFocusHighlight,
    setInlineEdgeEdit, setIsConsistencyPanelOpen, setPan, setReconcilePreview,
    setSelectedContainerId, setSelectedEdgeState, setSelectedGhostLocId, setSelectedLocId, setZoom,
  ]);

  const handleMoveGhostNode = useCallback(
    (externalLocId: string, x: number, y: number) => {
      if (!currentContainerId || effectiveMutatingLocked) return;
      const targetCont = containerMap.get(currentContainerId);
      if (!targetCont) return;
      const roundedX = Math.round(x);
      const roundedY = Math.round(y);
      const prevCoord = targetCont.ghost_coords?.[externalLocId];
      if (
        prevCoord &&
        Math.round(prevCoord.x) === roundedX &&
        Math.round(prevCoord.y) === roundedY
      ) {
        return;
      }
      patchContainer(
        currentContainerId,
        {
          ghost_coords: {
            ...(targetCont.ghost_coords ?? {}),
            [externalLocId]: { x: roundedX, y: roundedY },
          },
        },
        true
      );
    },
    [currentContainerId, effectiveMutatingLocked, containerMap, patchContainer]
  );

  const handleResetGhostCoords = useCallback(
    (externalLocId: string) => {
      if (!currentContainerId || effectiveMutatingLocked) return;
      const targetCont = containerMap.get(currentContainerId);
      if (!targetCont?.ghost_coords?.[externalLocId]) return;
      const { [externalLocId]: _removed, ...rest } = targetCont.ghost_coords;
      patchContainer(currentContainerId, { ghost_coords: rest }, true);
    },
    [currentContainerId, effectiveMutatingLocked, containerMap, patchContainer]
  );


  return {
    isMobileViewport,
    isMobileSheetExpanded,
    setIsMobileSheetExpanded,
    drillIntoContainer,
    handleJumpToContainer,
    handleFocusSearchResult,
    handleCenter,
    handleFocusInvalid,
    handleMoveGhostNode,
    handleResetGhostCoords,
  };
}
