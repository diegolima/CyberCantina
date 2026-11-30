import type {
  ThemeBackgroundSlot,
  ThemeCreateRequest,
  ThemeDuplicateRequest,
  ThemeLibraryResponse,
  ThemeRecord,
  ThemeUpdateRequest,
} from "../types";
import { API_BASE, fetchJson } from "./client";

export const themesApi = {
  getThemes: () => fetchJson<ThemeLibraryResponse>(`${API_BASE}/themes`),

  activateTheme: (themeId: string) =>
    fetchJson<ThemeLibraryResponse>(`${API_BASE}/themes/active`, {
      method: "PUT",
      body: JSON.stringify({ theme_id: themeId }),
    }),

  createTheme: (payload: ThemeCreateRequest) =>
    fetchJson<ThemeRecord>(`${API_BASE}/themes`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  duplicateTheme: (themeId: string, payload?: ThemeDuplicateRequest) =>
    fetchJson<ThemeRecord>(
      `${API_BASE}/themes/${encodeURIComponent(themeId)}/duplicate`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? {}),
      }
    ),

  updateTheme: (themeId: string, payload: ThemeUpdateRequest) =>
    fetchJson<ThemeRecord>(`${API_BASE}/themes/${encodeURIComponent(themeId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  deleteTheme: (themeId: string) =>
    fetchJson<{ deleted: boolean; theme_id: string; active_theme_id: string }>(
      `${API_BASE}/themes/${encodeURIComponent(themeId)}`,
      { method: "DELETE" }
    ),

  uploadThemeBackground: (
    themeId: string,
    slot: ThemeBackgroundSlot,
    file: File | Blob
  ) => {
    const formData = new FormData();
    formData.append("file", file);
    return fetchJson<ThemeRecord>(
      `${API_BASE}/themes/${encodeURIComponent(themeId)}/backgrounds/${encodeURIComponent(slot)}`,
      {
        method: "POST",
        body: formData,
      }
    );
  },

  clearThemeBackground: (themeId: string, slot: ThemeBackgroundSlot) =>
    fetchJson<ThemeRecord>(
      `${API_BASE}/themes/${encodeURIComponent(themeId)}/backgrounds/${encodeURIComponent(slot)}`,
      { method: "DELETE" }
    ),
};
