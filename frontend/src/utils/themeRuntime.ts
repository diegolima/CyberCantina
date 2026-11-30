import type {
  ThemeFontPreset,
  ThemeRadiusPreset,
  ThemeRecord,
} from "../types";
import { parseHexRgb, relativeLuminance } from "./themeContrast";

export const DEFAULT_THEME_ID = "builtin_scifi";
export const DEFAULT_ERROR_HEX = "#f43f5e";
export const PROTECTED_ERROR_HEXES: ReadonlySet<string> = new Set([
  "#f43f5e",
  "#e11d48",
  "#ef4444",
]);
const CACHE_KEY_PREFIX = "cybercantina.active_theme.";

export const BUILTIN_SCIFI_FALLBACK: ThemeRecord = {
  id: "builtin_scifi",
  name: "CyberCantina (Sci-Fi)",
  description: "Default deep navy-slate terminal aesthetic with amber and cyan highlights.",
  is_builtin: true,
  config: {
    colors: {
      bg_deep: "#0b0e14",
      bg_panel: "#111621",
      bg_card: "#171e2c",
      border_subtle: "#252f42",
      accent_primary: "#f59e0b",
      accent_secondary: "#06b6d4",
      accent_error: "#f43f5e",
    },
    backgrounds: {
      home_bg: { fallback_color: "#0b0e14", image_asset_id: null, image_url: null, dim_opacity: 0.7, blur_px: 0 },
      campaign_chat_bg: { fallback_color: "#0b0e14", image_asset_id: null, image_url: null, dim_opacity: 0.7, blur_px: 0 },
      campaign_left_pane_bg: { fallback_color: "#111621", image_asset_id: null, image_url: null, dim_opacity: 0.7, blur_px: 0 },
      campaign_right_pane_bg: { fallback_color: "#111621", image_asset_id: null, image_url: null, dim_opacity: 0.7, blur_px: 0 },
    },
    atmosphere: {
      card_opacity: 1.0,
      font_preset: "tech_sans",
      radius_preset: "balanced",
      surface_gradient: "none",
    },
    labels: {
      home_title: "Control Deck",
      home_subtitle:
        "Welcome to your central control deck. Explore worlds, manage characters, configure personas, or dive straight into active campaigns.",
      home_icon: "computer",
    },
  },
  created_at: "2026-01-01T00:00:00+00:00",
  updated_at: "2026-01-01T00:00:00+00:00",
};

function clampByte(n: number): number {
  return Math.max(0, Math.min(255, Math.round(n)));
}

function rgbToHex(r: number, g: number, b: number): string {
  const toHex = (v: number) => clampByte(v).toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

export function mixHex(hexA: string, hexB: string, weightB: number): string {
  const a = parseHexRgb(hexA);
  const b = parseHexRgb(hexB);
  if (!a || !b) return hexA;
  const w = Math.max(0, Math.min(1, weightB));
  return rgbToHex(
    a.r * (1 - w) + b.r * w,
    a.g * (1 - w) + b.g * w,
    a.b * (1 - w) + b.b * w
  );
}

export function hexToRgba(hex: string, alpha: number): string {
  const rgb = parseHexRgb(hex);
  if (!rgb) return `rgba(255, 255, 255, ${alpha})`;
  return `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${alpha})`;
}

const FONT_STACKS: Record<ThemeFontPreset, { display: string; body: string }> = {
  tech_sans: {
    display: '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
    body: '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
  },
  fantasy_serif: {
    display: 'Georgia, "Palatino Linotype", "Book Antiqua", serif',
    body: '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
  },
  soft_sans: {
    display: '"Quicksand", "Nunito", "Inter", "Segoe UI", system-ui, sans-serif',
    body: '"Quicksand", "Nunito", "Inter", "Segoe UI", system-ui, sans-serif',
  },
};

const RADIUS_SETS: Record<
  ThemeRadiusPreset,
  { sm: string; md: string; lg: string; xl: string }
> = {
  sharp: { sm: "2px", md: "3px", lg: "4px", xl: "6px" },
  balanced: { sm: "4px", md: "6px", lg: "8px", xl: "12px" },
  soft: { sm: "6px", md: "9px", lg: "12px", xl: "16px" },
};

export function buildThemeCssVariables(theme: ThemeRecord): Record<string, string> {
  const { colors, atmosphere, backgrounds } = theme.config;
  const fonts = FONT_STACKS[atmosphere.font_preset] ?? FONT_STACKS.tech_sans;
  const radii = RADIUS_SETS[atmosphere.radius_preset] ?? RADIUS_SETS.balanced;

  const cardHover = mixHex(colors.bg_card, "#ffffff", 0.06);
  const darkSoft = hexToRgba(colors.bg_panel, 0.58);
  const darkMed = hexToRgba(colors.bg_panel, 0.76);
  const darkDeep = hexToRgba(colors.bg_deep, 0.90);

  const primaryFg =
    relativeLuminance(colors.accent_primary) < 0.35
      ? mixHex(colors.accent_primary, "#ffffff", 0.45)
      : mixHex(colors.accent_primary, "#ffffff", 0.22);
  const primaryFgSoft = mixHex(colors.accent_primary, "#ffffff", 0.55);

  const secondaryFg =
    relativeLuminance(colors.accent_secondary) < 0.35
      ? mixHex(colors.accent_secondary, "#ffffff", 0.50)
      : mixHex(colors.accent_secondary, "#ffffff", 0.35);
  const secondaryBright = mixHex(colors.accent_secondary, "#ffffff", 0.25);

  const safeErrorColor = PROTECTED_ERROR_HEXES.has(colors.accent_error.toLowerCase())
    ? colors.accent_error.toLowerCase()
    : DEFAULT_ERROR_HEX;
  const errorFg = mixHex(safeErrorColor, "#ffffff", 0.45);
  const errorFgSoft = mixHex(safeErrorColor, "#ffffff", 0.65);

  return {
    "--bg-deep": colors.bg_deep,
    "--bg-panel": colors.bg_panel,
    "--bg-card": colors.bg_card,
    "--bg-card-hover": cardHover,
    "--border-subtle": colors.border_subtle,
    "--border-accent": colors.accent_primary,
    "--surface-dark-soft": darkSoft,
    "--surface-dark-med": darkMed,
    "--surface-dark-deep": darkDeep,

    "--accent-primary": colors.accent_primary,
    "--accent-secondary": colors.accent_secondary,
    "--accent-error": safeErrorColor,

    // Alias --accent-amber/--amber-* and --accent-cyan/--cyan-* to theme primary/secondary
    // so existing UI chrome re-themes cohesively while semantic warnings use --status-warning*.
    "--accent-amber": colors.accent_primary,
    "--amber-bg-subtle": hexToRgba(colors.accent_primary, 0.08),
    "--amber-bg": hexToRgba(colors.accent_primary, 0.14),
    "--amber-bg-hover": hexToRgba(colors.accent_primary, 0.24),
    "--amber-border-subtle": hexToRgba(colors.accent_primary, 0.28),
    "--amber-border": hexToRgba(colors.accent_primary, 0.42),
    "--amber-fg": primaryFg,
    "--amber-fg-soft": primaryFgSoft,

    "--accent-cyan": colors.accent_secondary,
    "--cyan-bg-subtle": hexToRgba(colors.accent_secondary, 0.08),
    "--cyan-bg": hexToRgba(colors.accent_secondary, 0.14),
    "--cyan-bg-hover": hexToRgba(colors.accent_secondary, 0.24),
    "--cyan-border-subtle": hexToRgba(colors.accent_secondary, 0.28),
    "--cyan-border": hexToRgba(colors.accent_secondary, 0.42),
    "--cyan-fg": secondaryFg,
    "--cyan-fg-bright": secondaryBright,

    "--accent-rose": safeErrorColor,
    "--rose-bg-subtle": hexToRgba(safeErrorColor, 0.10),
    "--rose-bg": hexToRgba(safeErrorColor, 0.15),
    "--rose-bg-hover": hexToRgba(safeErrorColor, 0.26),
    "--rose-border": hexToRgba(safeErrorColor, 0.45),
    "--rose-fg": errorFg,
    "--rose-fg-soft": errorFgSoft,

    "--font-display": fonts.display,
    "--font-body": fonts.body,
    "--radius-sm": radii.sm,
    "--radius-md": radii.md,
    "--radius-lg": radii.lg,
    "--radius-xl": radii.xl,
    "--card-surface-opacity": String(atmosphere.card_opacity),

    "--theme-home-fallback": backgrounds.home_bg.fallback_color,
    "--theme-chat-fallback": backgrounds.campaign_chat_bg.fallback_color,
    "--theme-left-pane-fallback": backgrounds.campaign_left_pane_bg.fallback_color,
    "--theme-right-pane-fallback": backgrounds.campaign_right_pane_bg.fallback_color,
  };
}

export function applyThemeToDocument(theme: ThemeRecord, doc: Document = document): void {
  const root = doc.documentElement;
  const vars = buildThemeCssVariables(theme);
  for (const [k, v] of Object.entries(vars)) {
    root.style.setProperty(k, v);
  }
  root.setAttribute("data-theme-gradient", theme.config.atmosphere.surface_gradient || "none");
  root.setAttribute("data-theme-id", theme.id);

  const metaTheme = doc.querySelector('meta[name="theme-color"]');
  if (metaTheme) {
    metaTheme.setAttribute("content", theme.config.colors.bg_deep);
  }
}

export function loadCachedTheme(userId?: string | null): ThemeRecord | null {
  if (!userId || typeof localStorage === "undefined") return null;
  try {
    const raw = localStorage.getItem(`${CACHE_KEY_PREFIX}${userId}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ThemeRecord;
    if (parsed && parsed.id && parsed.config?.colors?.bg_deep) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

export function saveCachedTheme(userId: string | null | undefined, theme: ThemeRecord): void {
  if (!userId || typeof localStorage === "undefined") return;
  try {
    localStorage.setItem(`${CACHE_KEY_PREFIX}${userId}`, JSON.stringify(theme));
  } catch {
    // ignore storage quota / private mode errors
  }
}

export function clearCachedTheme(userId?: string | null): void {
  if (typeof localStorage === "undefined") return;
  try {
    if (userId) {
      localStorage.removeItem(`${CACHE_KEY_PREFIX}${userId}`);
    } else {
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const key = localStorage.key(i);
        if (key && key.startsWith(CACHE_KEY_PREFIX)) {
          localStorage.removeItem(key);
        }
      }
    }
  } catch {
    // ignore storage quota / private mode errors
  }
}
