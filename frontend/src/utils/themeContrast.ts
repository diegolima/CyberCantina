import type { ThemeColors } from "../types";

export const DEFAULT_TEXT_PRIMARY_HEX = "#f1f5f9";
export const SURFACE_TEXT_MIN_CONTRAST = 4.5;
export const ACCENT_CARD_MIN_CONTRAST = 3.0;

export interface RgbColor {
  r: number;
  g: number;
  b: number;
}

export interface ThemeContrastIssue {
  role: keyof ThemeColors;
  label: string;
  ratio: number;
  threshold: number;
  message: string;
}

export function parseHexRgb(hex: string): RgbColor | null {
  if (typeof hex !== "string") return null;
  const clean = hex.trim();
  const match = /^#([0-9a-fA-F]{6})$/.exec(clean);
  if (!match) return null;
  const num = parseInt(match[1], 16);
  return {
    r: (num >> 16) & 0xff,
    g: (num >> 8) & 0xff,
    b: num & 0xff,
  };
}

function srgbChannelToLinear(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
}

export function relativeLuminance(hex: string): number {
  const rgb = parseHexRgb(hex);
  if (!rgb) return 0;
  return (
    0.2126 * srgbChannelToLinear(rgb.r) +
    0.7152 * srgbChannelToLinear(rgb.g) +
    0.0722 * srgbChannelToLinear(rgb.b)
  );
}

export function getContrastRatio(hexA: string, hexB: string): number {
  const lumA = relativeLuminance(hexA);
  const lumB = relativeLuminance(hexB);
  const lighter = Math.max(lumA, lumB);
  const darker = Math.min(lumA, lumB);
  return (lighter + 0.05) / (darker + 0.05);
}

export function evaluateThemeContrast(
  colors: ThemeColors,
  textPrimaryHex: string = DEFAULT_TEXT_PRIMARY_HEX
): ThemeContrastIssue[] {
  const issues: ThemeContrastIssue[] = [];

  const surfaceRoles: Array<{ role: keyof ThemeColors; label: string }> = [
    { role: "bg_deep", label: "Main Canvas" },
    { role: "bg_panel", label: "Panels & Sidebars" },
    { role: "bg_card", label: "Cards & Turn Bubbles" },
  ];
  for (const item of surfaceRoles) {
    const ratio = getContrastRatio(textPrimaryHex, colors[item.role]);
    if (ratio < SURFACE_TEXT_MIN_CONTRAST) {
      issues.push({
        role: item.role,
        label: item.label,
        ratio,
        threshold: SURFACE_TEXT_MIN_CONTRAST,
        message: `${item.label} contrast vs. text is ${ratio.toFixed(1)}:1 (recommended ≥ ${SURFACE_TEXT_MIN_CONTRAST}:1 for dark-mode legibility).`,
      });
    }
  }

  const accentRoles: Array<{ role: keyof ThemeColors; label: string }> = [
    { role: "accent_primary", label: "Primary Accent" },
    { role: "accent_secondary", label: "Secondary Accent" },
  ];
  for (const item of accentRoles) {
    const ratio = getContrastRatio(colors[item.role], colors.bg_card);
    if (ratio < ACCENT_CARD_MIN_CONTRAST) {
      issues.push({
        role: item.role,
        label: item.label,
        ratio,
        threshold: ACCENT_CARD_MIN_CONTRAST,
        message: `${item.label} contrast vs. Cards is ${ratio.toFixed(1)}:1 (recommended ≥ ${ACCENT_CARD_MIN_CONTRAST}:1).`,
      });
    }
  }

  return issues;
}
