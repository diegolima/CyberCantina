import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import type {
  LocationEdge,
  LocationNode,
} from "../../../types";
import type { MapContextMenuState } from "../MapDialogs";
import {
  DEFAULT_MAP_VIEWBOX_H,
  DEFAULT_MAP_VIEWBOX_W,
  DOUBLE_TAP_MAX_DIST_PX,
  DOUBLE_TAP_MAX_MS,
  TAP_MOVE_THRESHOLD_PX,
  computeDoubleTapZoomPan,
  computePanDeltaWorld,
  computePinchZoomPan,
  computeResponsiveViewBox,
  computeSvgClientScale,
  type MapViewBox,
} from "../mapGeometry";
import {
  clientToWorldPoint,
  parseCommittedEdgeDistance,
  stepEdgeDistanceDraft,
  type LinkDragState,
  type NodeDragState,
  type PortReassignDragState,
} from "../topologyProjection";
import type {
  ActiveInlineEdgeState,
  ArmedTouchPortState,
  CanvasPendingTapTarget,
  HoveredPortState,
} from "./canvasTypes";

export interface UseCanvasPointerGesturesParams {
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
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
  pan: { x: number; y: number };
  setPan: React.Dispatch<React.SetStateAction<{ x: number; y: number }>>;
  nodeDrag: NodeDragState | null;
  setNodeDrag: React.Dispatch<React.SetStateAction<NodeDragState | null>>;
  linkDrag: LinkDragState | null;
  setLinkDrag: React.Dispatch<React.SetStateAction<LinkDragState | null>>;
  portReassignDrag: PortReassignDragState | null;
  setPortReassignDrag?: React.Dispatch<
    React.SetStateAction<PortReassignDragState | null>
  >;
  selectedLocation: LocationNode | null;
  isMutatingLocked: boolean;
  isMobileViewport: boolean;
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedGhostLocId?: React.Dispatch<React.SetStateAction<string | null>>;
  onClearEdgeSelection?: () => void;
  setContextMenu: React.Dispatch<React.SetStateAction<MapContextMenuState | null>>;
  openContextMenuAt: (e: React.MouseEvent, target: MapContextMenuState["target"]) => void;
  onSelectEdgePair?: (edgeId: string) => void;
  onSelectEdgeBundle?: (edgeIds: string[]) => void;
  handleUpdateEdgeDistance: (edgeId: string, distanceMeters: number) => void;
  pickerMode?: boolean;
  onPickerLocationClick?: (locationId: string) => void;
  drillIntoContainer?: (contId: string | null) => void;
}

export function useCanvasPointerGestures({
  svgRef,
  canvasWrapRef,
  viewportGroupRef,
  panDragRef,
  zoom,
  setZoom,
  pan,
  setPan,
  nodeDrag,
  setNodeDrag,
  linkDrag,
  setLinkDrag,
  portReassignDrag,
  setPortReassignDrag,
  selectedLocation,
  isMutatingLocked,
  isMobileViewport,
  inlineEdgeEdit,
  setInlineEdgeEdit,
  setSelectedLocId,
  setSelectedContainerId,
  setSelectedGhostLocId,
  onClearEdgeSelection,
  setContextMenu,
  openContextMenuAt,
  onSelectEdgePair,
  onSelectEdgeBundle,
  handleUpdateEdgeDistance,
  pickerMode = false,
  onPickerLocationClick,
  drillIntoContainer,
}: UseCanvasPointerGesturesParams) {
  const [isPanning, setIsPanning] = useState(false);
  const [isPinching, setIsPinching] = useState(false);
  const [showMobileLegend, setShowMobileLegend] = useState(false);
  const [showMobileAddMenu, setShowMobileAddMenu] = useState(false);
  const [hoveredEdgePairKey, setHoveredEdgePairKey] = useState<string | null>(null);
  const [hoveredPort, setHoveredPort] = useState<HoveredPortState | null>(null);
  const [armedTouchPort, setArmedTouchPort] = useState<ArmedTouchPortState | null>(null);
  const [previewTimePairKeys, setPreviewTimePairKeys] = useState<Set<string>>(
    () => new Set()
  );

  useEffect(() => {
    if (!armedTouchPort) return;
    if (isMutatingLocked || selectedLocation?.id !== armedTouchPort.locationId) {
      setArmedTouchPort(null);
    }
  }, [armedTouchPort, isMutatingLocked, selectedLocation?.id]);

  const lastTouchEdgePreviewAtRef = useRef<number>(0);
  const toggleBadgeTimePreview = useCallback((pairKey: string) => {
    setPreviewTimePairKeys((prev) => {
      const next = new Set(prev);
      if (next.has(pairKey)) {
        next.delete(pairKey);
      } else {
        next.add(pairKey);
      }
      return next;
    });
  }, []);

  const [viewBox, setViewBox] = useState<MapViewBox>(() => ({
    x: -DEFAULT_MAP_VIEWBOX_W / 2,
    y: -DEFAULT_MAP_VIEWBOX_H / 2,
    width: DEFAULT_MAP_VIEWBOX_W,
    height: DEFAULT_MAP_VIEWBOX_H,
  }));
  const edgeHoverTimeoutRef = useRef<number | null>(null);
  const inlineInputRef = useRef<HTMLInputElement | null>(null);
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const panRef = useRef(pan);
  panRef.current = pan;
  const viewBoxRef = useRef(viewBox);
  viewBoxRef.current = viewBox;

  const panPointerIdRef = useRef<number | null>(null);
  const panPointerTypeRef = useRef<string>("mouse");
  const pendingTapTargetRef = useRef<CanvasPendingTapTarget>(null);
  const activeTouchPointersRef = useRef<Map<number, { clientX: number; clientY: number }>>(
    new Map()
  );
  const pinchStateRef = useRef<{
    initialZoom: number;
    initialDist: number;
    anchorWorld: { x: number; y: number };
  } | null>(null);
  const lastEmptyTapRef = useRef<{ time: number; clientX: number; clientY: number } | null>(
    null
  );

  // Aspect-adaptive viewBox via ResizeObserver so portrait phones render crisp, tappable nodes
  useEffect(() => {
    const el = canvasWrapRef?.current ?? svgRef.current?.parentElement ?? null;
    if (!el || typeof ResizeObserver === "undefined") return;
    const updateFromRect = (w: number, h: number) => {
      const next = computeResponsiveViewBox(w, h);
      setViewBox((prev) =>
        prev.width === next.width && prev.height === next.height ? prev : next
      );
    };
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      updateFromRect(rect.width, rect.height);
    }
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      updateFromRect(entry.contentRect.width, entry.contentRect.height);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [canvasWrapRef, svgRef]);

  const cancelEdgeHoverClear = () => {
    if (edgeHoverTimeoutRef.current !== null) {
      window.clearTimeout(edgeHoverTimeoutRef.current);
      edgeHoverTimeoutRef.current = null;
    }
  };

  const enterEdgeHover = (pairKey: string) => {
    cancelEdgeHoverClear();
    setHoveredEdgePairKey(pairKey);
  };

  const leaveEdgeHover = (pairKey: string) => {
    cancelEdgeHoverClear();
    edgeHoverTimeoutRef.current = window.setTimeout(() => {
      setHoveredEdgePairKey((curr) => (curr === pairKey ? null : curr));
    }, 90);
  };

  useEffect(() => {
    return () => {
      cancelEdgeHoverClear();
    };
  }, []);

  useEffect(() => {
    if (!inlineEdgeEdit?.edgeId) return;
    const input = inlineInputRef.current;
    if (!input) return;
    input.focus();
    input.select();
  }, [inlineEdgeEdit?.edgeId]);

  // Always clean up active touch pointers even after pinch/pan transitions to idle
  useEffect(() => {
    if (typeof window === "undefined") return;
    const removeTouchPointer = (e: PointerEvent) => {
      if (e.pointerType === "touch") {
        activeTouchPointersRef.current.delete(e.pointerId);
      }
    };
    const clearAllTouchPointers = () => {
      activeTouchPointersRef.current.clear();
    };
    window.addEventListener("pointerup", removeTouchPointer);
    window.addEventListener("pointercancel", removeTouchPointer);
    window.addEventListener("blur", clearAllTouchPointers);
    return () => {
      window.removeEventListener("pointerup", removeTouchPointer);
      window.removeEventListener("pointercancel", removeTouchPointer);
      window.removeEventListener("blur", clearAllTouchPointers);
    };
  }, []);

  // Unified pointer-event panning + two-finger pinch-to-zoom + tap/double-tap resolution
  useEffect(() => {
    if (!isPanning && !isPinching) return;

    const handleWindowPointerMove = (e: PointerEvent) => {
      if (e.pointerType === "touch" && activeTouchPointersRef.current.has(e.pointerId)) {
        activeTouchPointersRef.current.set(e.pointerId, {
          clientX: e.clientX,
          clientY: e.clientY,
        });
      }

      if (pinchStateRef.current && activeTouchPointersRef.current.size >= 2) {
        const pts = Array.from(activeTouchPointersRef.current.values());
        const p1 = pts[0];
        const p2 = pts[1];
        const svgRect = svgRef.current?.getBoundingClientRect();
        if (p1 && p2 && svgRect && svgRect.width > 0 && svgRect.height > 0) {
          const currentDist = Math.hypot(p2.clientX - p1.clientX, p2.clientY - p1.clientY);
          const midClient = {
            x: (p1.clientX + p2.clientX) / 2,
            y: (p1.clientY + p2.clientY) / 2,
          };
          const next = computePinchZoomPan({
            initialZoom: pinchStateRef.current.initialZoom,
            initialDist: pinchStateRef.current.initialDist,
            currentDist,
            anchorWorld: pinchStateRef.current.anchorWorld,
            midClient,
            svgRect,
            viewBox: viewBoxRef.current,
          });
          setZoom(next.zoom);
          setPan(next.pan);
        }
        return;
      }

      if (!panDragRef.current.active) return;
      if (
        panPointerIdRef.current !== null &&
        e.pointerId !== panPointerIdRef.current
      ) {
        return;
      }

      const rawDx = e.clientX - panDragRef.current.startClientX;
      const rawDy = e.clientY - panDragRef.current.startClientY;
      if (Math.hypot(rawDx, rawDy) > TAP_MOVE_THRESHOLD_PX) {
        panDragRef.current.moved = true;
        pendingTapTargetRef.current = null;
      }
      const svgRect = svgRef.current?.getBoundingClientRect();
      const svgScale = computeSvgClientScale(svgRect, viewBoxRef.current);
      const { dx, dy } = computePanDeltaWorld(
        rawDx,
        rawDy,
        svgScale,
        zoomRef.current || 1
      );
      setPan({
        x: panDragRef.current.origPanX + dx,
        y: panDragRef.current.origPanY + dy,
      });
    };

    const finishGesture = (e?: PointerEvent, cancelled = false) => {
      if (e && e.pointerType === "touch") {
        activeTouchPointersRef.current.delete(e.pointerId);
      } else if (!e) {
        activeTouchPointersRef.current.clear();
      }

      if (pinchStateRef.current) {
        if (activeTouchPointersRef.current.size < 2) {
          pinchStateRef.current = null;
          setIsPinching(false);
          panDragRef.current.active = false;
          panPointerIdRef.current = null;
          pendingTapTargetRef.current = null;
          setIsPanning(false);
        }
        return;
      }

      if (
        e &&
        panPointerIdRef.current !== null &&
        e.pointerId !== panPointerIdRef.current
      ) {
        return;
      }

      const pendingTap = pendingTapTargetRef.current;
      pendingTapTargetRef.current = null;

      if (
        !cancelled &&
        e &&
        panDragRef.current.active &&
        !panDragRef.current.moved &&
        panDragRef.current.button === 0 &&
        (e.button === 0 || e.pointerType === "touch")
      ) {
        if (pendingTap) {
          lastEmptyTapRef.current = null;
          setShowMobileLegend(false);
          setShowMobileAddMenu(false);
          if (pendingTap.kind === "location") {
            setSelectedContainerId(null);
            setSelectedGhostLocId?.(null);
            setSelectedLocId(pendingTap.id);
            if (pickerMode) {
              onPickerLocationClick?.(pendingTap.id);
            }
          } else if (pendingTap.kind === "container") {
            if (pickerMode && drillIntoContainer) {
              setSelectedGhostLocId?.(null);
              setSelectedLocId(null);
              setSelectedContainerId(null);
              drillIntoContainer(pendingTap.id);
            } else {
              setSelectedGhostLocId?.(null);
              setSelectedLocId(null);
              setSelectedContainerId(pendingTap.id);
            }
          } else if (pendingTap.kind === "ghost") {
            setSelectedContainerId(null);
            if (pickerMode) {
              setSelectedLocId(pendingTap.id);
              setSelectedGhostLocId?.(null);
              onPickerLocationClick?.(pendingTap.id);
            } else {
              setSelectedLocId(null);
              setSelectedGhostLocId?.(pendingTap.id);
            }
          } else if (pendingTap.kind === "edge-select") {
            pendingTap.select();
          } else if (pendingTap.kind === "edge-preview") {
            lastTouchEdgePreviewAtRef.current = Date.now();
            toggleBadgeTimePreview(pendingTap.pairKey);
          }
        } else {
          // Empty canvas tap: check touch double-tap focal zoom, else deselect
          const now = Date.now();
          const prevTap = lastEmptyTapRef.current;
          const isDoubleTap =
            e.pointerType === "touch" &&
            prevTap !== null &&
            now - prevTap.time <= DOUBLE_TAP_MAX_MS &&
            Math.hypot(e.clientX - prevTap.clientX, e.clientY - prevTap.clientY) <=
              DOUBLE_TAP_MAX_DIST_PX;

          if (isDoubleTap) {
            lastEmptyTapRef.current = null;
            const svgRect = svgRef.current?.getBoundingClientRect();
            if (svgRect && svgRect.width > 0 && svgRect.height > 0) {
              const tappedWorld = clientToWorldPoint(
                e.clientX,
                e.clientY,
                svgRef.current,
                viewportGroupRef.current,
                panRef.current,
                zoomRef.current || 1,
                viewBoxRef.current
              );
              const next = computeDoubleTapZoomPan({
                currentZoom: zoomRef.current || 1,
                tappedWorld,
                tapClient: { x: e.clientX, y: e.clientY },
                svgRect,
                viewBox: viewBoxRef.current,
              });
              setZoom(next.zoom);
              setPan(next.pan);
            }
          } else {
            if (e.pointerType === "touch") {
              lastEmptyTapRef.current = {
                time: now,
                clientX: e.clientX,
                clientY: e.clientY,
              };
            }
            setSelectedLocId(null);
            setSelectedContainerId(null);
            setSelectedGhostLocId?.(null);
            onClearEdgeSelection?.();
            setContextMenu(null);
            setInlineEdgeEdit(null);
            setArmedTouchPort(null);
            setShowMobileLegend(false);
            setShowMobileAddMenu(false);
          }
        }
      }

      panDragRef.current.active = false;
      panPointerIdRef.current = null;
      setIsPanning(false);
    };

    const handleWindowPointerUp = (e: PointerEvent) => finishGesture(e, false);
    const handleWindowPointerCancel = (e: PointerEvent) => finishGesture(e, true);
    const handleWindowBlur = () => finishGesture(undefined, true);

    window.addEventListener("pointermove", handleWindowPointerMove);
    window.addEventListener("pointerup", handleWindowPointerUp);
    window.addEventListener("pointercancel", handleWindowPointerCancel);
    window.addEventListener("blur", handleWindowBlur);
    return () => {
      window.removeEventListener("pointermove", handleWindowPointerMove);
      window.removeEventListener("pointerup", handleWindowPointerUp);
      window.removeEventListener("pointercancel", handleWindowPointerCancel);
      window.removeEventListener("blur", handleWindowBlur);
    };
  }, [
    isPanning,
    isPinching,
    panDragRef,
    svgRef,
    viewportGroupRef,
    setPan,
    setZoom,
    setSelectedLocId,
    setSelectedContainerId,
    setSelectedGhostLocId,
    onClearEdgeSelection,
    setContextMenu,
    setInlineEdgeEdit,
    pickerMode,
    onPickerLocationClick,
    drillIntoContainer,
    toggleBadgeTimePreview,
  ]);

  const selectRenderedEdge = (
    edge: {
      isAggregated: boolean;
      groupedEdges?: LocationEdge[];
      rawEdge: LocationEdge;
    },
    passagePairCount: number
  ) => {
    if (
      edge.isAggregated &&
      edge.groupedEdges &&
      edge.groupedEdges.length > 1 &&
      passagePairCount > 1
    ) {
      onSelectEdgeBundle?.(edge.groupedEdges.map((ge) => ge.id));
    } else {
      onSelectEdgePair?.(edge.rawEdge.id);
    }
  };

  const openEdgeEditor = (
    ev: React.MouseEvent,
    edge: {
      isAggregated: boolean;
      groupedEdges?: LocationEdge[];
      rawEdge: LocationEdge;
      distance_meters: number;
    },
    clipped: { midX: number; midY: number },
    passagePairCount: number,
    pairKey?: string
  ) => {
    ev.stopPropagation();
    if (pairKey) {
      setPreviewTimePairKeys((prev) => {
        if (!prev.has(pairKey)) return prev;
        const next = new Set(prev);
        next.delete(pairKey);
        return next;
      });
    }
    if (
      edge.isAggregated &&
      edge.groupedEdges &&
      edge.groupedEdges.length > 1 &&
      passagePairCount > 1
    ) {
      onSelectEdgeBundle?.(edge.groupedEdges.map((ge) => ge.id));
    } else if (!isMutatingLocked) {
      setInlineEdgeEdit({
        edgeId: edge.rawEdge.id,
        midX: clipped.midX,
        midY: clipped.midY,
        value: String(edge.distance_meters),
      });
    }
  };

  const handleSvgContextMenu = (
    e: React.MouseEvent,
    target?: MapContextMenuState["target"]
  ) => {
    if (isMobileViewport || panPointerTypeRef.current === "touch") {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (target) {
      openContextMenuAt(e, target);
    } else {
      e.preventDefault();
      setContextMenu(null);
    }
  };

  const handleSvgPointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    panPointerTypeRef.current = e.pointerType;

    if (e.pointerType === "touch") {
      if (e.isPrimary) {
        activeTouchPointersRef.current.clear();
        pinchStateRef.current = null;
      }
      activeTouchPointersRef.current.set(e.pointerId, {
        clientX: e.clientX,
        clientY: e.clientY,
      });

      if (activeTouchPointersRef.current.size >= 2) {
        // Engage two-finger midpoint pinch-to-zoom; cancel any active single-finger gesture
        setNodeDrag(null);
        setLinkDrag(null);
        setPortReassignDrag?.(null);
        setArmedTouchPort(null);
        panDragRef.current.active = false;
        panPointerIdRef.current = null;
        pendingTapTargetRef.current = null;
        lastEmptyTapRef.current = null;
        setIsPanning(false);

        const pts = Array.from(activeTouchPointersRef.current.values());
        const p1 = pts[0];
        const p2 = pts[1];
        if (p1 && p2) {
          const initialDist = Math.hypot(
            p2.clientX - p1.clientX,
            p2.clientY - p1.clientY
          );
          const midX = (p1.clientX + p2.clientX) / 2;
          const midY = (p1.clientY + p2.clientY) / 2;
          const anchorWorld = clientToWorldPoint(
            midX,
            midY,
            svgRef.current,
            viewportGroupRef.current,
            panRef.current,
            zoomRef.current || 1,
            viewBoxRef.current
          );
          pinchStateRef.current = {
            initialZoom: zoomRef.current || 1,
            initialDist: Math.max(1, initialDist),
            anchorWorld,
          };
          setIsPinching(true);
        }
        return;
      }
    }

    if ((e.button !== 0 && e.button !== 1) || nodeDrag || linkDrag || portReassignDrag) return;
    if (e.button === 1) {
      e.preventDefault();
    }
    panPointerIdRef.current = e.pointerId;
    panDragRef.current = {
      active: true,
      moved: false,
      button: e.button,
      startClientX: e.clientX,
      startClientY: e.clientY,
      origPanX: pan.x,
      origPanY: pan.y,
    };
    setIsPanning(true);
  };

  const commitInlineEdgeEdit = (activeInlineEdge: ActiveInlineEdgeState | null) => {
    if (!activeInlineEdge) return;
    const committed = parseCommittedEdgeDistance(activeInlineEdge.value);
    if (committed !== null) {
      handleUpdateEdgeDistance(activeInlineEdge.edgeId, committed);
    }
    setInlineEdgeEdit(null);
  };

  const stepInlineEdgeEdit = (
    activeInlineEdge: ActiveInlineEdgeState | null,
    direction: 1 | -1,
    fine = false
  ) => {
    if (!activeInlineEdge) return;
    setInlineEdgeEdit((prev) =>
      prev
        ? {
            ...prev,
            value: stepEdgeDistanceDraft(
              prev.value,
              direction,
              activeInlineEdge.fallbackMeters,
              fine
            ),
          }
        : null
    );
  };

  return {
    isPanning,
    showMobileLegend,
    setShowMobileLegend,
    showMobileAddMenu,
    setShowMobileAddMenu,
    hoveredEdgePairKey,
    setHoveredEdgePairKey,
    hoveredPort,
    setHoveredPort,
    armedTouchPort,
    setArmedTouchPort,
    previewTimePairKeys,
    lastTouchEdgePreviewAtRef,
    toggleBadgeTimePreview,
    viewBox,
    inlineInputRef,
    pendingTapTargetRef,
    lastEmptyTapRef,
    cancelEdgeHoverClear,
    enterEdgeHover,
    leaveEdgeHover,
    selectRenderedEdge,
    openEdgeEditor,
    commitInlineEdgeEdit,
    stepInlineEdgeEdit,
    handleSvgContextMenu,
    handleSvgPointerDown,
  };
}
