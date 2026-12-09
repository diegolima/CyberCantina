import { useCallback, useEffect, useRef, useState } from "react";
import type React from "react";
import {
  clampWorkspaceGmWidth,
  computeNextWorkspaceGmDoubleClickWidth,
  computeWorkspaceGmMaxWidth,
  readStoredWorkspaceGmWidth,
  WORKSPACE_GM_DEFAULT_WIDTH,
  WORKSPACE_GM_MIN_WIDTH,
  WORKSPACE_GM_RESIZE_STEP,
  writeStoredWorkspaceGmWidth,
} from "../utils/workspaceGmHelpers";

export interface UseWorkspaceGmDrawerResizeOptions {
  shellRef: React.RefObject<HTMLDivElement | null>;
  isDesktop: boolean;
}

export interface UseWorkspaceGmDrawerResizeReturn {
  width: number;
  minWidth: number;
  maxWidth: number;
  isResizing: boolean;
  handlePointerDown: (e: React.PointerEvent<HTMLDivElement>) => void;
  handleDoubleClick: () => void;
  handleKeyDown: (e: React.KeyboardEvent<HTMLDivElement>) => void;
}

const DEFAULT_SSR_VIEWPORT_WIDTH = 1440;

/**
 * Manages drag-to-resize, double-click reset/snap, keyboard resizing, and
 * viewport-aware clamping for the desktop Workspace Neuromancer drawer.
 */
export function useWorkspaceGmDrawerResize({
  shellRef,
  isDesktop,
}: UseWorkspaceGmDrawerResizeOptions): UseWorkspaceGmDrawerResizeReturn {
  const [viewportWidth, setViewportWidth] = useState<number>(() =>
    typeof window !== "undefined" ? window.innerWidth : DEFAULT_SSR_VIEWPORT_WIDTH
  );
  const [preferredWidth, setPreferredWidth] = useState<number>(
    () => readStoredWorkspaceGmWidth() ?? WORKSPACE_GM_DEFAULT_WIDTH
  );
  const [isResizing, setIsResizing] = useState(false);

  const isResizingRef = useRef(false);
  const liveDragWidthRef = useRef<number | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const cleanupDragRef = useRef<(() => void) | null>(null);

  const maxWidth = computeWorkspaceGmMaxWidth(viewportWidth);
  const width = clampWorkspaceGmWidth(preferredWidth, viewportWidth);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleWindowResize = () => {
      setViewportWidth(window.innerWidth);
    };
    window.addEventListener("resize", handleWindowResize);
    return () => window.removeEventListener("resize", handleWindowResize);
  }, []);

  useEffect(() => {
    if (isResizingRef.current) return;
    shellRef.current?.style.setProperty("--workspace-gm-width", `${width}px`);
  }, [shellRef, width]);

  useEffect(() => {
    return () => {
      cleanupDragRef.current?.();
      cleanupDragRef.current = null;
    };
  }, []);

  const commitWidth = useCallback((nextWidth: number) => {
    const vp =
      typeof window !== "undefined" ? window.innerWidth : DEFAULT_SSR_VIEWPORT_WIDTH;
    const clamped = clampWorkspaceGmWidth(nextWidth, vp);
    setPreferredWidth(clamped);
    writeStoredWorkspaceGmWidth(clamped);
  }, []);

  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!isDesktop || e.button !== 0 || typeof window === "undefined") return;
      e.preventDefault();

      cleanupDragRef.current?.();
      isResizingRef.current = true;
      setIsResizing(true);
      liveDragWidthRef.current = width;

      const applyLiveWidth = () => {
        rafIdRef.current = null;
        const next = liveDragWidthRef.current;
        if (next !== null) {
          shellRef.current?.style.setProperty("--workspace-gm-width", `${next}px`);
        }
      };

      const handlePointerMove = (ev: PointerEvent) => {
        const clamped = clampWorkspaceGmWidth(
          window.innerWidth - ev.clientX,
          window.innerWidth
        );
        liveDragWidthRef.current = clamped;
        if (rafIdRef.current === null) {
          rafIdRef.current = window.requestAnimationFrame(applyLiveWidth);
        }
      };

      const finishDrag = () => {
        cleanup();
        const finalWidth = liveDragWidthRef.current;
        liveDragWidthRef.current = null;
        isResizingRef.current = false;
        setIsResizing(false);
        if (finalWidth !== null) {
          commitWidth(finalWidth);
        }
      };

      const cleanup = () => {
        window.removeEventListener("pointermove", handlePointerMove);
        window.removeEventListener("pointerup", finishDrag);
        window.removeEventListener("pointercancel", finishDrag);
        if (rafIdRef.current !== null) {
          window.cancelAnimationFrame(rafIdRef.current);
          rafIdRef.current = null;
        }
        cleanupDragRef.current = null;
      };

      cleanupDragRef.current = cleanup;
      window.addEventListener("pointermove", handlePointerMove);
      window.addEventListener("pointerup", finishDrag);
      window.addEventListener("pointercancel", finishDrag);
    },
    [commitWidth, isDesktop, shellRef, width]
  );

  const handleDoubleClick = useCallback(() => {
    if (!isDesktop) return;
    commitWidth(computeNextWorkspaceGmDoubleClickWidth(width, viewportWidth));
  }, [commitWidth, isDesktop, viewportWidth, width]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (!isDesktop) return;
      let nextWidth: number | null = null;
      if (e.key === "ArrowLeft") {
        nextWidth = width + WORKSPACE_GM_RESIZE_STEP;
      } else if (e.key === "ArrowRight") {
        nextWidth = width - WORKSPACE_GM_RESIZE_STEP;
      } else if (e.key === "Home" || e.key === "Enter") {
        nextWidth = WORKSPACE_GM_DEFAULT_WIDTH;
      } else if (e.key === "End") {
        nextWidth = maxWidth;
      }
      if (nextWidth === null) return;
      e.preventDefault();
      commitWidth(nextWidth);
    },
    [commitWidth, isDesktop, maxWidth, width]
  );

  return {
    width,
    minWidth: WORKSPACE_GM_MIN_WIDTH,
    maxWidth,
    isResizing,
    handlePointerDown,
    handleDoubleClick,
    handleKeyDown,
  };
}
