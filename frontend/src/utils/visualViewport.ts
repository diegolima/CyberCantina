export const KEYBOARD_OVERLAY_THRESHOLD_PX = 80;
export const PINCH_ZOOM_SCALE_THRESHOLD = 1.01;
export const MIN_APP_VIEWPORT_HEIGHT_PX = 120;

export interface VisualViewportSnapshot {
  visualHeight: number;
  visualOffsetTop: number;
  visualScale: number;
  layoutHeight: number;
}

export interface VisualViewportLayout {
  viewportHeightPx: number | null;
  viewportOffsetTopPx: number;
  isKeyboardOverlay: boolean;
}

/**
 * Determines whether a mobile virtual keyboard is overlaying the layout viewport
 * (e.g., iOS Safari / PWA or Android `resizes-visual`), and returns the clamped
 * visual viewport height and top offset to pin the app shell above the keyboard.
 */
export function computeVisualViewportLayout(
  snapshot: VisualViewportSnapshot
): VisualViewportLayout {
  const { visualHeight, visualOffsetTop, visualScale, layoutHeight } = snapshot;

  if (
    !Number.isFinite(visualHeight) ||
    !Number.isFinite(visualOffsetTop) ||
    !Number.isFinite(visualScale) ||
    !Number.isFinite(layoutHeight) ||
    visualHeight <= 0 ||
    layoutHeight <= 0 ||
    visualScale > PINCH_ZOOM_SCALE_THRESHOLD
  ) {
    return {
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    };
  }

  const heightDelta = layoutHeight - visualHeight;
  if (heightDelta >= KEYBOARD_OVERLAY_THRESHOLD_PX) {
    return {
      viewportHeightPx: Math.max(
        MIN_APP_VIEWPORT_HEIGHT_PX,
        Math.round(visualHeight)
      ),
      viewportOffsetTopPx: Math.max(0, Math.round(visualOffsetTop)),
      isKeyboardOverlay: true,
    };
  }

  return {
    viewportHeightPx: null,
    viewportOffsetTopPx: 0,
    isKeyboardOverlay: false,
  };
}
