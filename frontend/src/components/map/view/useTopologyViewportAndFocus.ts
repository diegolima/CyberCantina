import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import { getViewportTier } from "../../../utils/campaignLayout";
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
  externalFocusRequest: {
    kind: "location" | "container";
    id: string;
    nonce: number;
  } | null;
  effectiveMutatingLocked: boolean;
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
  setPan: React.Dispatch<React.SetStateAction<{ x: number; y: number }>>;
  pendingSaveSelectionRef: React.MutableRefObject<PendingSaveSelectionSnapshot | null>;
  patchContainer: (contId: string, patch: Partial<LocationContainer>, pushUndo?: boolean) => void;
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
  }, [workingContainers, currentContainerId]);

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
  }, [workingContainers, selectedContainerId]);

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
  }, [workingLocations, selectedLocId]);

  useEffect(() => {
    if (
      inlineEdgeEdit &&
      !workingEdges.some((e) => e.id === inlineEdgeEdit.edgeId)
    ) {
      setInlineEdgeEdit(null);
    }
  }, [workingEdges, inlineEdgeEdit]);

  useEffect(() => {
    if (selectedLocId || selectedContainerId || selectedGhostLocId) {
      setSelectedEdgeState(null);
    }
  }, [selectedLocId, selectedContainerId, selectedGhostLocId]);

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
  }, [workingEdges, selectedEdgeState]);

  const [pendingCenterTarget, setPendingCenterTarget] = useState<{
    id: string;
    nonce: number;
  } | null>(null);
  const centerNonceRef = useRef(0);

  useEffect(() => {
    if (!pendingCenterTarget) return;
    const pt = fullMapCoords[pendingCenterTarget.id];
    if (!pt) return;
    setPan({
      x: pt.x === 0 ? 0 : -pt.x,
      y: pt.y === 0 ? 0 : -pt.y,
    });
    setPendingCenterTarget(null);
  }, [pendingCenterTarget, fullMapCoords]);

  const drillIntoContainer = useCallback((contId: string | null) => {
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
  }, []);

  const handleJumpToContainer = useCallback(
    (targetContainerId: string | null, focusLocId?: string) => {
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
          id: focusLocId,
          nonce: ++centerNonceRef.current,
        });
      }
    },
    [currentContainerId, fullMapCoords, locationMap]
  );

  const handleFocusSearchResult = useCallback(
    (match: MapSearchMatch) => {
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
    [containerMap, locationMap, drillIntoContainer, handleJumpToContainer]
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
  ]);

  const handleFocusInvalid = useCallback(() => {
    const firstId = reachabilityReport.unreachableIds[0];
    if (!firstId) return;
    const loc = locationMap.get(firstId);
    if (!loc) return;
    if ((loc.container_id ?? null) !== currentContainerId) {
      setCurrentContainerId(loc.container_id ?? null);
    }
    setSelectedContainerId(null);
    setSelectedGhostLocId(null);
    setSelectedEdgeState(null);
    setSelectedLocId(loc.id);
  }, [reachabilityReport.unreachableIds, locationMap, currentContainerId]);

  const lastExternalFocusNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!externalFocusRequest) return;
    if (lastExternalFocusNonceRef.current === externalFocusRequest.nonce) return;
    lastExternalFocusNonceRef.current = externalFocusRequest.nonce;

    if (externalFocusRequest.kind === "location") {
      const targetLoc = locationMap.get(externalFocusRequest.id);
      if (!targetLoc) return;
      handleJumpToContainer(targetLoc.container_id ?? null, targetLoc.id);
      return;
    }

    const targetCont = containerMap.get(externalFocusRequest.id);
    if (!targetCont) return;
    setCurrentContainerId(targetCont.parent_container_id ?? null);
    setSelectedLocId(null);
    setSelectedGhostLocId(null);
    setSelectedEdgeState(null);
    setSelectedContainerId(targetCont.id);
    setContextMenu(null);
    setInlineEdgeEdit(null);
    setZoom(1);
    if (
      typeof targetCont.ui_x === "number" &&
      Number.isFinite(targetCont.ui_x) &&
      typeof targetCont.ui_y === "number" &&
      Number.isFinite(targetCont.ui_y)
    ) {
      setPan({
        x: targetCont.ui_x === 0 ? 0 : -targetCont.ui_x,
        y: targetCont.ui_y === 0 ? 0 : -targetCont.ui_y,
      });
    } else {
      setPan({ x: 0, y: 0 });
      setPendingCenterTarget({
        id: targetCont.id,
        nonce: ++centerNonceRef.current,
      });
    }
  }, [externalFocusRequest, locationMap, containerMap, handleJumpToContainer]);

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
