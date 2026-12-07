import { describe, expect, it } from "vitest";
import {
  KEYBOARD_OVERLAY_THRESHOLD_PX,
  MIN_APP_VIEWPORT_HEIGHT_PX,
  computeVisualViewportLayout,
} from "../visualViewport";

describe("computeVisualViewportLayout", () => {
  it("keeps layout viewport defaults when keyboard is closed or resizes-content already shrank innerHeight", () => {
    expect(
      computeVisualViewportLayout({
        visualHeight: 900,
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 900,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });

    // Android Chrome with interactive-widget=resizes-content shrinks layoutHeight to match visualHeight
    expect(
      computeVisualViewportLayout({
        visualHeight: 480,
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 480,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });

    // Small browser chrome delta below threshold should not trigger keyboard overlay mode
    expect(
      computeVisualViewportLayout({
        visualHeight: 800 - (KEYBOARD_OVERLAY_THRESHOLD_PX - 1),
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 800,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });
  });

  it("detects iOS / resizes-visual keyboard overlay and clamps offsetTop and min height", () => {
    expect(
      computeVisualViewportLayout({
        visualHeight: 508,
        visualOffsetTop: 180,
        visualScale: 1,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: 508,
      viewportOffsetTopPx: 180,
      isKeyboardOverlay: true,
    });

    // Negative rubber-band overscroll offsetTop clamps to 0
    expect(
      computeVisualViewportLayout({
        visualHeight: 500,
        visualOffsetTop: -12,
        visualScale: 1,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: 500,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: true,
    });

    // Very tiny visualHeight clamps up to MIN_APP_VIEWPORT_HEIGHT_PX
    expect(
      computeVisualViewportLayout({
        visualHeight: 80,
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: MIN_APP_VIEWPORT_HEIGHT_PX,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: true,
    });
  });

  it("ignores pinch-zoom scale > 1.01 and non-finite or non-positive metrics", () => {
    expect(
      computeVisualViewportLayout({
        visualHeight: 400,
        visualOffsetTop: 100,
        visualScale: 1.5,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });

    expect(
      computeVisualViewportLayout({
        visualHeight: Number.NaN,
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });

    expect(
      computeVisualViewportLayout({
        visualHeight: 0,
        visualOffsetTop: 0,
        visualScale: 1,
        layoutHeight: 844,
      })
    ).toEqual({
      viewportHeightPx: null,
      viewportOffsetTopPx: 0,
      isKeyboardOverlay: false,
    });
  });
});
