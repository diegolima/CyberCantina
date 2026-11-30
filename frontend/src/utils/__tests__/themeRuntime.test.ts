import { describe, expect, it } from "vitest";
import { evaluateThemeContrast, getContrastRatio } from "../themeContrast";
import {
  applyThemeToDocument,
  buildThemeCssVariables,
  BUILTIN_SCIFI_FALLBACK,
} from "../themeRuntime";
import { computeSuggestedBundleName } from "../importExportLogic";
import type { ThemeRecord } from "../../types";

describe("themeContrast & themeRuntime", () => {
  it("computes WCAG contrast ratios and flags low-contrast surfaces or accents", () => {
    const scifiIssues = evaluateThemeContrast(BUILTIN_SCIFI_FALLBACK.config.colors);
    expect(scifiIssues).toEqual([]);
    expect(getContrastRatio("#f1f5f9", "#0b0e14")).toBeGreaterThan(15);

    const badSurfaceIssues = evaluateThemeContrast({
      ...BUILTIN_SCIFI_FALLBACK.config.colors,
      bg_card: "#e2e8f0", // far too bright for light text
    });
    expect(
      badSurfaceIssues.some((i) => i.role === "bg_card" && i.threshold === 4.5)
    ).toBe(true);

    const badAccentIssues = evaluateThemeContrast({
      ...BUILTIN_SCIFI_FALLBACK.config.colors,
      accent_primary: "#22203a", // too low contrast against dark card
    });
    expect(
      badAccentIssues.some((i) => i.role === "accent_primary" && i.threshold === 3.0)
    ).toBe(true);
  });

  it("derives theme CSS variables including amber/cyan aliasing without overwriting status warnings", () => {
    const animeTheme: ThemeRecord = {
      ...BUILTIN_SCIFI_FALLBACK,
      id: "builtin_anime",
      name: "Sakura Twilight (Anime)",
      config: {
        ...BUILTIN_SCIFI_FALLBACK.config,
        colors: {
          bg_deep: "#10101e",
          bg_panel: "#18172b",
          bg_card: "#22203a",
          border_subtle: "#393560",
          accent_primary: "#818cf8",
          accent_secondary: "#f472b6",
          accent_error: "#ef4444",
        },
        atmosphere: {
          card_opacity: 0.9,
          font_preset: "soft_sans",
          radius_preset: "soft",
          surface_gradient: "anime_twilight",
        },
      },
    };

    const vars = buildThemeCssVariables(animeTheme);
    expect(vars["--bg-deep"]).toBe("#10101e");
    expect(vars["--accent-primary"]).toBe("#818cf8");
    expect(vars["--accent-amber"]).toBe("#818cf8");
    expect(vars["--accent-secondary"]).toBe("#f472b6");
    expect(vars["--accent-cyan"]).toBe("#f472b6");
    expect(vars["--accent-error"]).toBe("#ef4444");
    expect(vars["--radius-lg"]).toBe("12px");
    expect(vars["--card-surface-opacity"]).toBe("0.9");
    expect(vars["--status-warning"]).toBeUndefined();

    // Non-error accent_error values are clamped to #f43f5e
    const clampedVars = buildThemeCssVariables({
      ...animeTheme,
      config: {
        ...animeTheme.config,
        colors: { ...animeTheme.config.colors, accent_error: "#10b981" },
      },
    });
    expect(clampedVars["--accent-error"]).toBe("#f43f5e");
    expect(clampedVars["--accent-rose"]).toBe("#f43f5e");

    // Verify applyThemeToDocument updates CSS vars, data attributes, and <meta name="theme-color">
    const props = new Map<string, string>();
    const attrs = new Map<string, string>();
    let metaContent = "#0b0e14";
    const mockDoc = {
      documentElement: {
        style: {
          setProperty: (k: string, v: string) => props.set(k, v),
        },
        setAttribute: (k: string, v: string) => attrs.set(k, v),
      },
      querySelector: (sel: string) =>
        sel === 'meta[name="theme-color"]'
          ? {
              setAttribute: (_k: string, v: string) => {
                metaContent = v;
              },
            }
          : null,
    } as unknown as Document;

    applyThemeToDocument(animeTheme, mockDoc);
    expect(props.get("--bg-deep")).toBe("#10101e");
    expect(attrs.get("data-theme-gradient")).toBe("anime_twilight");
    expect(metaContent).toBe("#10101e");
  });

  it("computes bundle names for single and multiple themes", () => {
    expect(
      computeSuggestedBundleName([], [], [], [BUILTIN_SCIFI_FALLBACK])
    ).toBe("CyberCantina (Sci-Fi)");
    expect(
      computeSuggestedBundleName([], [], [], [
        BUILTIN_SCIFI_FALLBACK,
        { ...BUILTIN_SCIFI_FALLBACK, id: "t2", name: "Two" },
      ])
    ).toBe("Themes");
  });
});
