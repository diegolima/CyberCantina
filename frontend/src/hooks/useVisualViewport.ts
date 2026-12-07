import { useEffect, useRef } from "react";
import {
  computeVisualViewportLayout,
  type VisualViewportLayout,
} from "../utils/visualViewport";

export const APP_VIEWPORT_HEIGHT_VAR = "--app-viewport-height";
export const APP_VIEWPORT_OFFSET_TOP_VAR = "--app-viewport-offset-top";

const FOCUSOUT_RESYNC_DELAY_MS = 150;

/**
 * Synchronizes `--app-viewport-height`, `--app-viewport-offset-top`, and
 * `data-keyboard-open` on `<html>` when a mobile software keyboard overlays
 * the layout viewport instead of resizing it (e.g. iOS Safari / standalone PWA).
 */
export function useVisualViewport(): void {
  const lastAppliedRef = useRef<VisualViewportLayout | null>(null);

  useEffect(() => {
    if (typeof window === "undefined" || typeof document === "undefined") {
      return undefined;
    }

    const root = document.documentElement;
    let focusOutTimerId: number | null = null;

    const clearViewportOverrides = () => {
      root.style.removeProperty(APP_VIEWPORT_HEIGHT_VAR);
      root.style.removeProperty(APP_VIEWPORT_OFFSET_TOP_VAR);
      delete root.dataset.keyboardOpen;
      lastAppliedRef.current = null;
    };

    const syncViewport = () => {
      const vv = window.visualViewport;
      if (!vv) {
        if (lastAppliedRef.current?.isKeyboardOverlay) {
          clearViewportOverrides();
        }
        return;
      }

      const next = computeVisualViewportLayout({
        visualHeight: vv.height,
        visualOffsetTop: vv.offsetTop,
        visualScale: vv.scale,
        layoutHeight: window.innerHeight,
      });

      const prev = lastAppliedRef.current;
      if (
        prev &&
        prev.isKeyboardOverlay === next.isKeyboardOverlay &&
        prev.viewportHeightPx === next.viewportHeightPx &&
        prev.viewportOffsetTopPx === next.viewportOffsetTopPx
      ) {
        return;
      }

      lastAppliedRef.current = next;

      if (next.isKeyboardOverlay && next.viewportHeightPx !== null) {
        root.style.setProperty(
          APP_VIEWPORT_HEIGHT_VAR,
          `${next.viewportHeightPx}px`
        );
        root.style.setProperty(
          APP_VIEWPORT_OFFSET_TOP_VAR,
          `${next.viewportOffsetTopPx}px`
        );
        root.dataset.keyboardOpen = "true";
      } else {
        root.style.removeProperty(APP_VIEWPORT_HEIGHT_VAR);
        root.style.removeProperty(APP_VIEWPORT_OFFSET_TOP_VAR);
        delete root.dataset.keyboardOpen;
      }
    };

    const handleFocusOut = () => {
      if (focusOutTimerId !== null) {
        window.clearTimeout(focusOutTimerId);
      }
      focusOutTimerId = window.setTimeout(() => {
        focusOutTimerId = null;
        syncViewport();
      }, FOCUSOUT_RESYNC_DELAY_MS);
    };

    syncViewport();

    const vv = window.visualViewport;
    vv?.addEventListener("resize", syncViewport);
    vv?.addEventListener("scroll", syncViewport);
    window.addEventListener("resize", syncViewport);
    window.addEventListener("orientationchange", syncViewport);
    document.addEventListener("focusout", handleFocusOut);

    return () => {
      if (focusOutTimerId !== null) {
        window.clearTimeout(focusOutTimerId);
      }
      vv?.removeEventListener("resize", syncViewport);
      vv?.removeEventListener("scroll", syncViewport);
      window.removeEventListener("resize", syncViewport);
      window.removeEventListener("orientationchange", syncViewport);
      document.removeEventListener("focusout", handleFocusOut);
      clearViewportOverrides();
    };
  }, []);
}
