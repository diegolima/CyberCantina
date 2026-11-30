export type ThemeFontPreset = "tech_sans" | "fantasy_serif" | "soft_sans";
export type ThemeRadiusPreset = "sharp" | "balanced" | "soft";
export type ThemeHeroIcon =
  | "computer"
  | "book_open"
  | "flame"
  | "sparkles"
  | "compass"
  | "moon"
  | "crown"
  | "castle"
  | "wand"
  | "globe";
export type ThemeBackgroundSlot =
  | "home_bg"
  | "campaign_chat_bg"
  | "campaign_left_pane_bg"
  | "campaign_right_pane_bg";
export type ThemeSurfaceGradient =
  | "none"
  | "scifi_grid"
  | "fantasy_hearth"
  | "anime_twilight";

export interface ThemeColors {
  bg_deep: string;
  bg_panel: string;
  bg_card: string;
  border_subtle: string;
  accent_primary: string;
  accent_secondary: string;
  accent_error: string;
}

export interface ThemeBackgroundSlotConfig {
  fallback_color: string;
  image_asset_id?: string | null;
  image_url?: string | null;
  dim_opacity: number;
  blur_px: number;
}

export interface ThemeBackgrounds {
  home_bg: ThemeBackgroundSlotConfig;
  campaign_chat_bg: ThemeBackgroundSlotConfig;
  campaign_left_pane_bg: ThemeBackgroundSlotConfig;
  campaign_right_pane_bg: ThemeBackgroundSlotConfig;
}

export interface ThemeAtmosphere {
  card_opacity: number;
  font_preset: ThemeFontPreset;
  radius_preset: ThemeRadiusPreset;
  surface_gradient: ThemeSurfaceGradient;
}

export interface ThemeLabels {
  home_title: string;
  home_subtitle: string;
  home_icon: ThemeHeroIcon;
}

export interface ThemeConfig {
  colors: ThemeColors;
  backgrounds: ThemeBackgrounds;
  atmosphere: ThemeAtmosphere;
  labels: ThemeLabels;
}

export interface ThemeRecord {
  id: string;
  name: string;
  description: string;
  is_builtin: boolean;
  config: ThemeConfig;
  created_at: string;
  updated_at: string;
}

export interface ThemeLibraryResponse {
  active_theme_id: string;
  themes: ThemeRecord[];
}

export interface ThemeCreateRequest {
  name: string;
  description?: string;
  config: ThemeConfig;
  activate?: boolean;
}

export interface ThemeUpdateRequest {
  name?: string;
  description?: string;
  config?: ThemeConfig;
}

export interface ThemeDuplicateRequest {
  name?: string;
  activate?: boolean;
}
