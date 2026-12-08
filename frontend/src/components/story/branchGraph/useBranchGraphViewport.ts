import type React from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CampaignStateBundle } from "../../../types";
import {
  buildBranchGraphModel,
  clampGraphZoom,
  computeAncestorPath,
  computeBranchPinchViewport,
  computeCenterNodeViewport,
  computeFitGraphViewport,
  findContainingEpisodeId,
  type BranchGraphNode,
  type EpisodeGroupMeta,
} from "../branchGraphLayout";
import { buildFallbackEpisodeVariant } from "./branchGraphTextHelpers";

export interface UseBranchGraphViewportOptions {
  bundle: CampaignStateBundle;
  isMutatingLocked: boolean;
  initialSelectedNodeId?: string | null;
  initialEpisodeExpandOverrides?: Record<string, boolean>;
  focusSelectedOnMount: boolean;
  onSwitchTimeline: (tipTurnId: string) => Promise<void> | void;
  onBranchFromTurn: (turnId: string) => Promise<void> | void;
}

export function useBranchGraphViewport({
  bundle,
  isMutatingLocked,
  initialSelectedNodeId,
  initialEpisodeExpandOverrides,
  focusSelectedOnMount,
  onSwitchTimeline,
  onBranchFromTurn,
}: UseBranchGraphViewportOptions) {
  const activeLeafId =
    bundle.campaign.active_leaf_turn_id ??
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id ??
    null;

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(
    initialSelectedNodeId ?? activeLeafId
  );
  const [expandedAnchors, setExpandedAnchors] = useState<Set<string>>(() => new Set());
  const [episodeExpandOverrides, setEpisodeExpandOverrides] = useState<Record<string, boolean>>(
    () => {
      const next: Record<string, boolean> = { ...(initialEpisodeExpandOverrides ?? {}) };
      if (initialSelectedNodeId) {
        const epId = findContainingEpisodeId(
          {
            allTurns: bundle.all_turn_nodes,
            activeBranchTurns: bundle.active_branch_turns,
            activeLeafId,
            episodicChunks: bundle.episodic_chunks,
            allEpisodicChunks: bundle.all_episodic_chunks,
          },
          initialSelectedNodeId
        );
        if (epId && next[epId] === undefined) {
          next[epId] = true;
        }
      }
      return next;
    }
  );
  const [variantIndexByEpisode, setVariantIndexByEpisode] = useState<Record<string, number>>({});
  const [showAllSwipes, setShowAllSwipes] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 40, y: 40 });
  const [isPanning, setIsPanning] = useState(false);
  const [isSwitching, setIsSwitching] = useState(false);

  const stageRef = useRef<HTMLDivElement>(null);
  const hasInitializedViewportRef = useRef(false);
  const prevActiveLeafRef = useRef<string | null>(activeLeafId);
  const pendingPanAnchorRef = useRef<{
    targetNodeId: string;
    oldWorldX: number;
    oldWorldY: number;
  } | null>(null);
  const panDragRef = useRef<{
    active: boolean;
    moved: boolean;
    startClientX: number;
    startClientY: number;
    origPanX: number;
    origPanY: number;
  }>({
    active: false,
    moved: false,
    startClientX: 0,
    startClientY: 0,
    origPanX: 0,
    origPanY: 0,
  });
  const activePointersRef = useRef<Map<number, { clientX: number; clientY: number }>>(
    new Map()
  );
  const pinchStartRef = useRef<{
    startZoom: number;
    startPan: { x: number; y: number };
    startCenter: { x: number; y: number };
    startDistance: number;
  } | null>(null);

  // Reset per-episode overrides when the active timeline leaf changes so active-tip auto-expansion applies cleanly
  useEffect(() => {
    if (prevActiveLeafRef.current !== activeLeafId) {
      prevActiveLeafRef.current = activeLeafId;
      setEpisodeExpandOverrides({});
      setVariantIndexByEpisode({});
    }
  }, [activeLeafId]);

  const locationNamesById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of bundle.visible_locations ?? []) {
      map[loc.id] = loc.name;
    }
    if (bundle.active_location?.id && bundle.active_location?.name) {
      map[bundle.active_location.id] = bundle.active_location.name;
    }
    return map;
  }, [bundle.visible_locations, bundle.active_location]);

  const model = useMemo(
    () =>
      buildBranchGraphModel({
        allTurns: bundle.all_turn_nodes,
        activeBranchTurns: bundle.active_branch_turns,
        activeLeafId,
        episodicChunks: bundle.episodic_chunks,
        allEpisodicChunks: bundle.all_episodic_chunks,
        locationNamesById,
        expandedSwipeAnchorIds: expandedAnchors,
        episodeExpandOverrides,
        showAllSwipes,
      }),
    [
      bundle.all_turn_nodes,
      bundle.active_branch_turns,
      activeLeafId,
      bundle.episodic_chunks,
      bundle.all_episodic_chunks,
      locationNamesById,
      expandedAnchors,
      episodeExpandOverrides,
      showAllSwipes,
    ]
  );

  // Apply pan anchoring after episode expand/collapse so the toggled episode stays pinned on screen
  useEffect(() => {
    const anchor = pendingPanAnchorRef.current;
    if (!anchor) return;
    pendingPanAnchorRef.current = null;
    const nextNode = model.nodeById[anchor.targetNodeId];
    if (!nextNode) return;
    const dx = (nextNode.x - anchor.oldWorldX) * zoom;
    const dy = (nextNode.y - anchor.oldWorldY) * zoom;
    if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
      setPan((prev) => ({ x: prev.x - dx, y: prev.y - dy }));
    }
  }, [model, zoom]);

  // Keep selectedNodeId valid across swipe/episode collapse or turn changes
  const activeLeafContainingEpisodeId = useMemo(
    () => model.episodes.find((ep) => ep.containsActiveLeaf && model.nodeById[ep.id])?.id ?? null,
    [model.episodes, model.nodeById]
  );

  const effectiveSelectedId =
    selectedNodeId && model.nodeById[selectedNodeId]
      ? selectedNodeId
      : activeLeafId && model.nodeById[activeLeafId]
      ? activeLeafId
      : activeLeafContainingEpisodeId ?? model.nodes[0]?.id ?? null;

  const selectedNode: BranchGraphNode | null = effectiveSelectedId
    ? model.nodeById[effectiveSelectedId] ?? null
    : null;

  const selectedPath = useMemo(
    () => computeAncestorPath(model.nodeById, effectiveSelectedId),
    [model.nodeById, effectiveSelectedId]
  );

  const getStageSize = useCallback(() => {
    const rect = stageRef.current?.getBoundingClientRect();
    return {
      width: rect && rect.width > 0 ? rect.width : 860,
      height: rect && rect.height > 0 ? rect.height : 420,
    };
  }, []);

  const handleFitGraph = useCallback(() => {
    const { width, height } = getStageSize();
    const next = computeFitGraphViewport(model.bounds, width, height, 48);
    setZoom(next.zoom);
    setPan(next.pan);
  }, [getStageSize, model.bounds]);

  const handleCenterOnActive = useCallback(() => {
    const target =
      (activeLeafId ? model.nodeById[activeLeafId] : null) ??
      (activeLeafContainingEpisodeId ? model.nodeById[activeLeafContainingEpisodeId] : null) ??
      model.nodes[0];
    if (!target) return;
    const { width, height } = getStageSize();
    const next = computeCenterNodeViewport(target, width, height, Math.max(zoom, 0.85));
    setZoom(next.zoom);
    setPan(next.pan);
  }, [
    activeLeafContainingEpisodeId,
    activeLeafId,
    getStageSize,
    model.nodeById,
    model.nodes,
    zoom,
  ]);

  // Keep selectedNodeId and enclosing episode expansion synced if initialSelectedNodeId changes while mounted
  const prevInitialSelectedRef = useRef<string | null | undefined>(initialSelectedNodeId);
  useEffect(() => {
    if (prevInitialSelectedRef.current === initialSelectedNodeId) return;
    prevInitialSelectedRef.current = initialSelectedNodeId;
    if (!initialSelectedNodeId) return;
    setSelectedNodeId(initialSelectedNodeId);
    const epId = findContainingEpisodeId(
      {
        allTurns: bundle.all_turn_nodes,
        activeBranchTurns: bundle.active_branch_turns,
        activeLeafId,
        episodicChunks: bundle.episodic_chunks,
        allEpisodicChunks: bundle.all_episodic_chunks,
      },
      initialSelectedNodeId
    );
    if (epId) {
      setEpisodeExpandOverrides((prev) => (prev[epId] ? prev : { ...prev, [epId]: true }));
    }
  }, [
    activeLeafId,
    bundle.active_branch_turns,
    bundle.all_episodic_chunks,
    bundle.all_turn_nodes,
    bundle.episodic_chunks,
    initialSelectedNodeId,
  ]);

  // Initial viewport alignment once mounted
  useEffect(() => {
    if (hasInitializedViewportRef.current || model.nodes.length === 0) return;
    hasInitializedViewportRef.current = true;
    const { width, height } = getStageSize();
    const explicitTarget = initialSelectedNodeId
      ? model.nodeById[initialSelectedNodeId] ?? null
      : null;

    if (focusSelectedOnMount && explicitTarget) {
      const centered = computeCenterNodeViewport(explicitTarget, width, height, 0.92);
      setZoom(centered.zoom);
      setPan(centered.pan);
      return;
    }

    const fit = computeFitGraphViewport(model.bounds, width, height, 48);
    if (fit.zoom >= 0.72) {
      setZoom(fit.zoom);
      setPan(fit.pan);
    } else {
      const target =
        explicitTarget ??
        (activeLeafId ? model.nodeById[activeLeafId] : null) ??
        (activeLeafContainingEpisodeId ? model.nodeById[activeLeafContainingEpisodeId] : null) ??
        model.nodes[0];
      if (target) {
        const centered = computeCenterNodeViewport(target, width, height, 0.9);
        setZoom(centered.zoom);
        setPan(centered.pan);
      } else {
        setZoom(fit.zoom);
        setPan(fit.pan);
      }
    }
  }, [
    activeLeafContainingEpisodeId,
    activeLeafId,
    focusSelectedOnMount,
    getStageSize,
    initialSelectedNodeId,
    model.bounds,
    model.nodeById,
    model.nodes,
  ]);

  const toggleExpandedAnchor = useCallback((anchorId: string) => {
    setExpandedAnchors((prev) => {
      const next = new Set(prev);
      if (next.has(anchorId)) next.delete(anchorId);
      else next.add(anchorId);
      return next;
    });
  }, []);

  const toggleEpisodeExpanded = useCallback(
    (episodeId: string, expand: boolean) => {
      const ep = model.episodeById[episodeId];
      if (!ep) return;

      if (expand) {
        const epNode = model.nodeById[episodeId];
        const firstTurnId = ep.turnIds[0];
        if (epNode && firstTurnId) {
          pendingPanAnchorRef.current = {
            targetNodeId: firstTurnId,
            oldWorldX: epNode.x,
            oldWorldY: epNode.y,
          };
        }
        if (effectiveSelectedId === episodeId) {
          setSelectedNodeId(
            ep.containsActiveLeaf && activeLeafId ? activeLeafId : firstTurnId ?? null
          );
        }
      } else {
        const firstTurnNode = model.nodeById[ep.turnIds[0]];
        if (firstTurnNode) {
          pendingPanAnchorRef.current = {
            targetNodeId: episodeId,
            oldWorldX: firstTurnNode.x,
            oldWorldY: firstTurnNode.y,
          };
        }
        if (effectiveSelectedId && ep.turnIds.includes(effectiveSelectedId)) {
          setSelectedNodeId(episodeId);
        }
      }

      setEpisodeExpandOverrides((prev) => ({
        ...prev,
        [episodeId]: expand,
      }));
    },
    [activeLeafId, effectiveSelectedId, model.episodeById, model.nodeById]
  );

  const handleToggleAllEpisodes = useCallback(() => {
    if (model.episodes.length === 0) return;
    const shouldExpandAll = model.collapsedEpisodeCount > 0;
    const next: Record<string, boolean> = {};
    for (const ep of model.episodes) {
      next[ep.id] = shouldExpandAll;
    }
    setEpisodeExpandOverrides(next);
  }, [model.collapsedEpisodeCount, model.episodes]);

  const stepEpisodeVariant = useCallback(
    (episodeId: string, delta: number) => {
      const ep = model.episodeById[episodeId];
      if (!ep || ep.summaryVariants.length <= 1) return;
      const total = ep.summaryVariants.length;
      setVariantIndexByEpisode((prev) => {
        const curr = prev[episodeId] ?? 0;
        const nextIdx = (((curr + delta) % total) + total) % total;
        return { ...prev, [episodeId]: nextIdx };
      });
    },
    [model.episodeById]
  );

  const getActiveVariant = useCallback(
    (ep: EpisodeGroupMeta) => {
      const total = ep.summaryVariants.length;
      if (total === 0) {
        return buildFallbackEpisodeVariant(ep);
      }
      const raw = variantIndexByEpisode[ep.id] ?? 0;
      const index = ((raw % total) + total) % total;
      return { index, variant: ep.summaryVariants[index] };
    },
    [variantIndexByEpisode]
  );

  const applyZoomAroundPoint = useCallback(
    (nextZoomRaw: number, clientX?: number, clientY?: number) => {
      const nextZoom = clampGraphZoom(nextZoomRaw);
      const rect = stageRef.current?.getBoundingClientRect();
      const pivotX =
        rect && clientX !== undefined ? clientX - rect.left : (rect?.width ?? 860) / 2;
      const pivotY =
        rect && clientY !== undefined ? clientY - rect.top : (rect?.height ?? 420) / 2;

      setPan((prevPan) => {
        const worldX = (pivotX - prevPan.x) / zoom;
        const worldY = (pivotY - prevPan.y) / zoom;
        return {
          x: pivotX - worldX * nextZoom,
          y: pivotY - worldY * nextZoom,
        };
      });
      setZoom(nextZoom);
    },
    [zoom]
  );

  const handleWheel: React.WheelEventHandler<SVGSVGElement> = (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    applyZoomAroundPoint(zoom * factor, e.clientX, e.clientY);
  };

  const handlePointerDown: React.PointerEventHandler<SVGSVGElement> = (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const target = e.target as Element | null;
    if (target?.closest("[data-graph-interactive='true']")) {
      return;
    }

    activePointersRef.current.set(e.pointerId, {
      clientX: e.clientX,
      clientY: e.clientY,
    });

    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore synthetic pointer capture errors
    }

    if (activePointersRef.current.size === 2) {
      const pts = Array.from(activePointersRef.current.values());
      const dx = pts[1].clientX - pts[0].clientX;
      const dy = pts[1].clientY - pts[0].clientY;
      pinchStartRef.current = {
        startZoom: zoom,
        startPan: { ...pan },
        startCenter: {
          x: (pts[0].clientX + pts[1].clientX) / 2,
          y: (pts[0].clientY + pts[1].clientY) / 2,
        },
        startDistance: Math.hypot(dx, dy) || 1,
      };
      panDragRef.current.active = false;
      setIsPanning(false);
      return;
    }

    if (activePointersRef.current.size === 1) {
      pinchStartRef.current = null;
      panDragRef.current = {
        active: true,
        moved: false,
        startClientX: e.clientX,
        startClientY: e.clientY,
        origPanX: pan.x,
        origPanY: pan.y,
      };
      setIsPanning(true);
    }
  };

  const handlePointerMove: React.PointerEventHandler<SVGSVGElement> = (e) => {
    if (activePointersRef.current.has(e.pointerId)) {
      activePointersRef.current.set(e.pointerId, {
        clientX: e.clientX,
        clientY: e.clientY,
      });
    }

    if (activePointersRef.current.size >= 2 && pinchStartRef.current) {
      const pts = Array.from(activePointersRef.current.values());
      const dx = pts[1].clientX - pts[0].clientX;
      const dy = pts[1].clientY - pts[0].clientY;
      const currentDistance = Math.hypot(dx, dy);
      const currentCenter = {
        x: (pts[0].clientX + pts[1].clientX) / 2,
        y: (pts[0].clientY + pts[1].clientY) / 2,
      };
      const rect = stageRef.current?.getBoundingClientRect() ?? { left: 0, top: 0 };
      const next = computeBranchPinchViewport({
        startZoom: pinchStartRef.current.startZoom,
        startPan: pinchStartRef.current.startPan,
        startCenter: pinchStartRef.current.startCenter,
        startDistance: pinchStartRef.current.startDistance,
        currentCenter,
        currentDistance,
        stageRect: { left: rect.left, top: rect.top },
      });
      setZoom(next.zoom);
      setPan(next.pan);
      return;
    }

    if (!panDragRef.current.active) return;
    const dx = e.clientX - panDragRef.current.startClientX;
    const dy = e.clientY - panDragRef.current.startClientY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
      panDragRef.current.moved = true;
    }
    setPan({
      x: panDragRef.current.origPanX + dx,
      y: panDragRef.current.origPanY + dy,
    });
  };

  const handlePointerUp: React.PointerEventHandler<SVGSVGElement> = (e) => {
    activePointersRef.current.delete(e.pointerId);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }

    if (activePointersRef.current.size === 1) {
      pinchStartRef.current = null;
      const remaining = Array.from(activePointersRef.current.values())[0];
      panDragRef.current = {
        active: true,
        moved: true,
        startClientX: remaining.clientX,
        startClientY: remaining.clientY,
        origPanX: pan.x,
        origPanY: pan.y,
      };
      setIsPanning(true);
      return;
    }

    if (activePointersRef.current.size === 0) {
      pinchStartRef.current = null;
      panDragRef.current.active = false;
      setIsPanning(false);
    }
  };

  const handleTriggerSwitchTimeline = async (tipTurnId: string) => {
    if (isMutatingLocked || isSwitching) return;
    setIsSwitching(true);
    try {
      await onSwitchTimeline(tipTurnId);
    } finally {
      setIsSwitching(false);
    }
  };

  const handleTriggerBranchFrom = async (turnId: string) => {
    if (isMutatingLocked || isSwitching) return;
    setIsSwitching(true);
    try {
      await onBranchFromTurn(turnId);
    } finally {
      setIsSwitching(false);
    }
  };

  return {
    stageRef,
    model,
    activeLeafId,
    episodeExpandOverrides,
    effectiveSelectedId,
    selectedNode,
    selectedPath,
    expandedAnchors,
    showAllSwipes,
    setShowAllSwipes,
    zoom,
    pan,
    isPanning,
    isSwitching,
    setSelectedNodeId,
    handleFitGraph,
    handleCenterOnActive,
    toggleExpandedAnchor,
    toggleEpisodeExpanded,
    handleToggleAllEpisodes,
    stepEpisodeVariant,
    getActiveVariant,
    applyZoomAroundPoint,
    handleWheel,
    handlePointerDown,
    handlePointerMove,
    handlePointerUp,
    handleTriggerSwitchTimeline,
    handleTriggerBranchFrom,
  };
}
