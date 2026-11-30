import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { ThemeRecord, UserProfile } from "../types";
import {
  applyThemeToDocument,
  BUILTIN_SCIFI_FALLBACK,
  clearCachedTheme,
  DEFAULT_THEME_ID,
  loadCachedTheme,
  saveCachedTheme,
} from "../utils/themeRuntime";

export interface ThemeContextValue {
  themes: ThemeRecord[];
  activeThemeId: string;
  activeTheme: ThemeRecord;
  previewingTheme: ThemeRecord | null;
  effectiveTheme: ThemeRecord;
  loading: boolean;
  refreshThemes: () => Promise<void>;
  activateTheme: (themeId: string) => Promise<void>;
  setThemesAndActive: (themes: ThemeRecord[], activeThemeId?: string) => void;
  setPreviewTheme: (draft: ThemeRecord | null) => void;
  invalidateThemeCache: () => void;
}

export const ThemeContext = createContext<ThemeContextValue>({
  themes: [BUILTIN_SCIFI_FALLBACK],
  activeThemeId: DEFAULT_THEME_ID,
  activeTheme: BUILTIN_SCIFI_FALLBACK,
  previewingTheme: null,
  effectiveTheme: BUILTIN_SCIFI_FALLBACK,
  loading: false,
  refreshThemes: async () => undefined,
  activateTheme: async () => undefined,
  setThemesAndActive: () => undefined,
  setPreviewTheme: () => undefined,
  invalidateThemeCache: () => undefined,
});

export interface ThemeProviderProps {
  currentUser: UserProfile | null;
  children: React.ReactNode;
}

export const ThemeProvider: React.FC<ThemeProviderProps> = ({ currentUser, children }) => {
  const userId = currentUser?.id ?? null;

  const [themes, setThemes] = useState<ThemeRecord[]>(() => {
    const cached = loadCachedTheme(userId);
    return cached ? [cached] : [BUILTIN_SCIFI_FALLBACK];
  });
  const [activeThemeId, setActiveThemeId] = useState<string>(
    () => currentUser?.active_theme_id || DEFAULT_THEME_ID
  );
  const [previewingTheme, setPreviewTheme] = useState<ThemeRecord | null>(null);
  const [loading, setLoading] = useState(false);

  const activeTheme = useMemo(() => {
    const safeThemes =
      Array.isArray(themes) && themes.length > 0 ? themes : [BUILTIN_SCIFI_FALLBACK];
    const found = safeThemes.find((t) => t.id === activeThemeId);
    if (found) return found;
    const cached = loadCachedTheme(userId);
    if (cached && cached.id === activeThemeId) return cached;
    return safeThemes[0] || BUILTIN_SCIFI_FALLBACK;
  }, [themes, activeThemeId, userId]);

  const effectiveTheme = previewingTheme || activeTheme;

  // Apply CSS tokens & <meta name="theme-color"> whenever effectiveTheme changes
  useEffect(() => {
    if (typeof document !== "undefined") {
      applyThemeToDocument(effectiveTheme, document);
    }
  }, [effectiveTheme]);

  const refreshThemes = useCallback(async () => {
    if (!userId) {
      setThemes([BUILTIN_SCIFI_FALLBACK]);
      setActiveThemeId(DEFAULT_THEME_ID);
      setPreviewTheme(null);
      return;
    }
    setLoading(true);
    try {
      const res = await api.getThemes();
      const nextThemes = Array.isArray(res?.themes) ? res.themes : [];
      if (nextThemes.length === 0) {
        return;
      }
      const nextActiveId =
        typeof res?.active_theme_id === "string" && res.active_theme_id.trim().length > 0
          ? res.active_theme_id
          : DEFAULT_THEME_ID;
      setThemes(nextThemes);
      setActiveThemeId(nextActiveId);
      const nextActive =
        nextThemes.find((t) => t.id === nextActiveId) || BUILTIN_SCIFI_FALLBACK;
      saveCachedTheme(userId, nextActive);
    } catch {
      // keep current/cached theme on transient fetch error
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    if (!userId) {
      clearCachedTheme(null);
      setThemes([BUILTIN_SCIFI_FALLBACK]);
      setActiveThemeId(DEFAULT_THEME_ID);
      setPreviewTheme(null);
      return;
    }
    const cached = loadCachedTheme(userId);
    if (cached) {
      setThemes((prev) => {
        const safePrev = Array.isArray(prev) ? prev : [];
        return safePrev.some((t) => t.id === cached.id) ? safePrev : [cached, ...safePrev];
      });
      setActiveThemeId(cached.id);
    } else if (currentUser?.active_theme_id) {
      setActiveThemeId(currentUser.active_theme_id);
    }
    void refreshThemes();
  }, [userId, currentUser?.active_theme_id, refreshThemes]);

  const activateTheme = useCallback(
    async (themeId: string) => {
      const res = await api.activateTheme(themeId);
      const nextThemes = Array.isArray(res?.themes) ? res.themes : [];
      if (nextThemes.length === 0) {
        return;
      }
      const nextActiveId =
        typeof res?.active_theme_id === "string" && res.active_theme_id.trim().length > 0
          ? res.active_theme_id
          : themeId;
      setThemes(nextThemes);
      setActiveThemeId(nextActiveId);
      const nextActive =
        nextThemes.find((t) => t.id === nextActiveId) || BUILTIN_SCIFI_FALLBACK;
      saveCachedTheme(userId, nextActive);
    },
    [userId]
  );

  const setThemesAndActive = useCallback(
    (nextThemes: ThemeRecord[], nextActiveId?: string) => {
      if (!Array.isArray(nextThemes) || nextThemes.length === 0) {
        return;
      }
      setThemes(nextThemes);
      const targetId = nextActiveId ?? activeThemeId;
      if (nextActiveId) {
        setActiveThemeId(nextActiveId);
      }
      const nextActive = nextThemes.find((t) => t.id === targetId);
      if (nextActive && userId) {
        saveCachedTheme(userId, nextActive);
      }
    },
    [activeThemeId, userId]
  );

  const invalidateThemeCache = useCallback(() => {
    clearCachedTheme(userId);
  }, [userId]);

  const value = useMemo<ThemeContextValue>(
    () => ({
      themes,
      activeThemeId,
      activeTheme,
      previewingTheme,
      effectiveTheme,
      loading,
      refreshThemes,
      activateTheme,
      setThemesAndActive,
      setPreviewTheme,
      invalidateThemeCache,
    }),
    [
      themes,
      activeThemeId,
      activeTheme,
      previewingTheme,
      effectiveTheme,
      loading,
      refreshThemes,
      activateTheme,
      setThemesAndActive,
      invalidateThemeCache,
    ]
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
};

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
