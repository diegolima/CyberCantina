import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  Eye,
  Image as ImageIcon,
  Palette,
  Plus,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Type,
  Upload,
} from "lucide-react";
import { api } from "../../api";
import { useTheme } from "../../providers/ThemeContext";
import type {
  AppSettings,
  ThemeBackgroundSlot,
  ThemeColors,
  ThemeConfig,
  ThemeFontPreset,
  ThemeRadiusPreset,
  ThemeRecord,
  UserProfile,
} from "../../types";
import { evaluateThemeContrast } from "../../utils/themeContrast";
import { BUILTIN_SCIFI_FALLBACK } from "../../utils/themeRuntime";
import { formatMediaBytes } from "../../utils/importExportLogic";
import {
  THEME_HERO_ICON_OPTIONS,
  ThemeHeroIconGlyph,
} from "../shared/ThemeHeroIconGlyph";
import {
  type SchematicTarget,
  ThemeSchematicPreview,
} from "./ThemeSchematicPreview";

export interface ProfileAppearanceTabProps {
  user: UserProfile;
  appSettings?: AppSettings | null;
  setStatusMsg: (msg: string | null) => void;
  setErrorMsg: (msg: string | null) => void;
  onOpenImportModal?: () => void;
  onUserUpdated?: (updated: UserProfile) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

type EditorSection = "colors" | "backgrounds" | "atmosphere";

const COLOR_ROLE_META: ReadonlyArray<{
  key: keyof Omit<ThemeColors, "accent_error">;
  label: string;
  hint: string;
  swatches: string[];
}> = [
  {
    key: "bg_deep",
    label: "Main Canvas",
    hint: "Primary workspace & chat backdrop",
    swatches: ["#0b0e14", "#120f0d", "#10101e", "#0c1412", "#141016"],
  },
  {
    key: "bg_panel",
    label: "Panels & Sidebars",
    hint: "Navbar, left sidebar, right inspector",
    swatches: ["#111621", "#1b1613", "#18172b", "#111c19", "#1d1620"],
  },
  {
    key: "bg_card",
    label: "Cards & Turn Bubbles",
    hint: "Story turn cards, home deck, modals",
    swatches: ["#171e2c", "#241e19", "#22203a", "#172622", "#261e2b"],
  },
  {
    key: "border_subtle",
    label: "Borders",
    hint: "Dividers and card outlines",
    swatches: ["#252f42", "#3d3126", "#393560", "#273f38", "#3f3047"],
  },
  {
    key: "accent_primary",
    label: "Primary Accent",
    hint: "Active tabs, focus rings, primary buttons",
    swatches: ["#f59e0b", "#d4a04a", "#818cf8", "#34d399", "#fb7185"],
  },
  {
    key: "accent_secondary",
    label: "Secondary Accent",
    hint: "Hover highlights, badges, telemetry",
    swatches: ["#06b6d4", "#5fa88e", "#f472b6", "#38bdf8", "#a78bfa"],
  },
];

const BACKGROUND_SLOTS_META: ReadonlyArray<{
  slot: ThemeBackgroundSlot;
  label: string;
  desc: string;
}> = [
  { slot: "home_bg", label: "Home Background", desc: "Backdrop behind the Home workspace" },
  {
    slot: "campaign_chat_bg",
    label: "Campaign Chat Backdrop",
    desc: "Backdrop behind turn cards",
  },
  {
    slot: "campaign_left_pane_bg",
    label: "Campaign Left Pane",
    desc: "Backdrop for the left campaign sidebar",
  },
  {
    slot: "campaign_right_pane_bg",
    label: "Campaign Right Pane",
    desc: "Backdrop for the right live inspector",
  },
];

function cloneThemeRecord(theme: ThemeRecord): ThemeRecord {
  return JSON.parse(JSON.stringify(theme)) as ThemeRecord;
}

export const ProfileAppearanceTab: React.FC<ProfileAppearanceTabProps> = ({
  user,
  appSettings = null,
  setStatusMsg,
  setErrorMsg,
  onOpenImportModal,
  onUserUpdated,
  onDirtyChange,
}) => {
  const {
    themes,
    activeThemeId,
    activateTheme,
    refreshThemes,
    setThemesAndActive,
    setPreviewTheme,
  } = useTheme();

  const [selectedThemeId, setSelectedThemeId] = useState<string>(activeThemeId);
  const selectedTheme = useMemo(
    () =>
      themes.find((t) => t.id === selectedThemeId) ||
      themes.find((t) => t.id === activeThemeId) ||
      themes[0] ||
      BUILTIN_SCIFI_FALLBACK,
    [themes, selectedThemeId, activeThemeId]
  );

  const [draft, setDraft] = useState<ThemeRecord>(() => cloneThemeRecord(selectedTheme));
  const [dirty, setDirty] = useState(false);
  const [livePreview, setLivePreview] = useState(false);
  const [previewView, setPreviewView] = useState<"home" | "campaign">("home");
  const [editorSection, setEditorSection] = useState<EditorSection>("colors");
  const [selectedTarget, setSelectedTarget] = useState<SchematicTarget | null>({
    kind: "color",
    role: "bg_deep",
  });
  const [focusedSlot, setFocusedSlot] = useState<ThemeBackgroundSlot>("home_bg");
  const [busy, setBusy] = useState(false);
  const [uploadingSlot, setUploadingSlot] = useState<ThemeBackgroundSlot | null>(null);
  const fileInputsRef = useRef<Partial<Record<ThemeBackgroundSlot, HTMLInputElement | null>>>({});

  // Sync draft when switching selected theme or receiving refreshed library (unless dirty)
  useEffect(() => {
    if (!dirty) {
      setDraft(cloneThemeRecord(selectedTheme));
    }
  }, [selectedTheme, dirty]);

  // Live preview wiring (clears automatically when toggled off or modal unmounts)
  useEffect(() => {
    if (livePreview && !selectedTheme.is_builtin) {
      setPreviewTheme(draft);
    } else {
      setPreviewTheme(null);
    }
  }, [livePreview, draft, selectedTheme.is_builtin, setPreviewTheme]);

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
      setPreviewTheme(null);
    };
  }, [onDirtyChange, setPreviewTheme]);

  const contrastIssues = useMemo(
    () => evaluateThemeContrast(draft.config.colors),
    [draft.config.colors]
  );

  const uploadsDisabledByAdmin =
    user.role !== "admin" && appSettings?.allow_image_uploads === false;
  const uploadDisabledTooltip =
    "Image uploads are currently disabled by the server administrator.";

  const refreshUserQuotaStats = () => {
    void api
      .getAuthStatus()
      .then((st) => {
        if (st.user) {
          onUserUpdated?.(st.user);
        }
      })
      .catch(() => {});
  };

  const handleSelectThemeCard = (theme: ThemeRecord) => {
    setStatusMsg(null);
    setErrorMsg(null);
    setSelectedThemeId(theme.id);
    setDraft(cloneThemeRecord(theme));
    setDirty(false);
    setLivePreview(false);
  };

  const handleSelectTarget = (target: SchematicTarget) => {
    setSelectedTarget(target);
    if (target.kind === "color") {
      setEditorSection("colors");
    } else if (target.kind === "background") {
      setEditorSection("backgrounds");
      setFocusedSlot(target.slot);
      if (target.slot === "home_bg") {
        setPreviewView("home");
      } else {
        setPreviewView("campaign");
      }
    } else if (target.kind === "labels") {
      setEditorSection("atmosphere");
    }
  };

  const updateDraftConfig = (updater: (cfg: ThemeConfig) => ThemeConfig) => {
    setDraft((prev) => ({
      ...prev,
      config: updater(prev.config),
    }));
    setDirty(true);
  };

  const handleActivate = async (themeId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await activateTheme(themeId);
      setStatusMsg("Theme applied.");
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to apply theme.");
    } finally {
      setBusy(false);
    }
  };

  const handleDuplicate = async (sourceId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const created = await api.duplicateTheme(sourceId, { activate: true });
      await refreshThemes();
      setSelectedThemeId(created.id);
      setDraft(cloneThemeRecord(created));
      setDirty(false);
      setStatusMsg(`Created custom copy "${created.name}" and applied it.`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to duplicate theme.");
    } finally {
      setBusy(false);
    }
  };

  const handleNewTheme = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const created = await api.createTheme({
        name: "My Custom Theme",
        description: "Custom workspace theme",
        config: BUILTIN_SCIFI_FALLBACK.config,
        activate: false,
      });
      await refreshThemes();
      setSelectedThemeId(created.id);
      setDraft(cloneThemeRecord(created));
      setDirty(false);
      setStatusMsg(`Created "${created.name}".`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to create custom theme.");
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async (andApply: boolean) => {
    if (draft.is_builtin) return;
    const cleanName = draft.name.trim();
    const cleanTitle = draft.config.labels.home_title.trim();
    const cleanSubtitle = draft.config.labels.home_subtitle.trim();
    if (!cleanName || !cleanTitle || !cleanSubtitle) {
      setErrorMsg("Theme name, Home Hero Title, and Home Hero Subtitle cannot be empty.");
      return;
    }
    const cleanConfig: ThemeConfig = {
      ...draft.config,
      labels: {
        ...draft.config.labels,
        home_title: cleanTitle,
        home_subtitle: cleanSubtitle,
      },
    };
    setBusy(true);
    setErrorMsg(null);
    try {
      const saved = await api.updateTheme(draft.id, {
        name: cleanName,
        description: draft.description.trim(),
        config: cleanConfig,
      });
      if (andApply) {
        await activateTheme(saved.id);
      } else {
        const nextList = themes.map((t) => (t.id === saved.id ? saved : t));
        setThemesAndActive(nextList);
      }
      setDraft(cloneThemeRecord(saved));
      setDirty(false);
      setStatusMsg(andApply ? `Saved and applied "${saved.name}".` : `Saved "${saved.name}".`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to save theme.");
    } finally {
      setBusy(false);
    }
  };

  const handleDiscard = () => {
    setDraft(cloneThemeRecord(selectedTheme));
    setDirty(false);
    setLivePreview(false);
    setStatusMsg("Discarded unsaved theme changes.");
  };

  const handleDeleteTheme = async (themeId: string, themeName: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.deleteTheme(themeId);
      await refreshThemes();
      const nextId = res.active_theme_id || BUILTIN_SCIFI_FALLBACK.id;
      setSelectedThemeId(nextId);
      setDirty(false);
      refreshUserQuotaStats();
      setStatusMsg(`Deleted theme "${themeName}".`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to delete theme.");
    } finally {
      setBusy(false);
    }
  };

  const handleUploadSlotBackground = async (
    slot: ThemeBackgroundSlot,
    file: File
  ) => {
    if (draft.is_builtin) return;
    setUploadingSlot(slot);
    setErrorMsg(null);
    try {
      const updated = await api.uploadThemeBackground(draft.id, slot, file);
      // Sync ONLY the updated slot's image_asset_id/image_url into the local draft
      setDraft((prev) => ({
        ...prev,
        updated_at: updated.updated_at,
        config: {
          ...prev.config,
          backgrounds: {
            ...prev.config.backgrounds,
            [slot]: {
              ...prev.config.backgrounds[slot],
              image_asset_id: updated.config.backgrounds[slot].image_asset_id ?? null,
              image_url: updated.config.backgrounds[slot].image_url ?? null,
            },
          },
        },
      }));
      await refreshThemes();
      refreshUserQuotaStats();
      setStatusMsg(`Uploaded background image for ${slot.replace(/_/g, " ")}.`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to upload theme background.");
    } finally {
      setUploadingSlot(null);
    }
  };

  const handleClearSlotBackground = async (slot: ThemeBackgroundSlot) => {
    if (draft.is_builtin) return;
    setUploadingSlot(slot);
    setErrorMsg(null);
    try {
      const updated = await api.clearThemeBackground(draft.id, slot);
      setDraft((prev) => ({
        ...prev,
        updated_at: updated.updated_at,
        config: {
          ...prev.config,
          backgrounds: {
            ...prev.config.backgrounds,
            [slot]: {
              ...prev.config.backgrounds[slot],
              image_asset_id: null,
              image_url: null,
            },
          },
        },
      }));
      await refreshThemes();
      refreshUserQuotaStats();
      setStatusMsg(`Cleared background image for ${slot.replace(/_/g, " ")}.`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to clear background image.");
    } finally {
      setUploadingSlot(null);
    }
  };

  const handleExportTheme = async (themeId: string) => {
    setErrorMsg(null);
    try {
      await api.exportTheme(themeId, true);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to export theme.");
    }
  };

  const isCustomEditable = !selectedTheme.is_builtin;
  const quotaHint =
    user.media_quota_bytes != null && user.media_bytes_used != null
      ? `${formatMediaBytes(user.media_bytes_used)} / ${formatMediaBytes(user.media_quota_bytes)} used`
      : null;

  return (
    <div className="appearance-studio">
      {/* Theme Library Shelf */}
      <div className="appearance-shelf-header">
        <div>
          <div className="appearance-section-title">Theme Library</div>
          <div className="appearance-section-sub">
            Switch between Sci-Fi, Fantasy, Anime presets, or customize your own themes.
          </div>
        </div>
        <div className="appearance-shelf-actions">
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={handleNewTheme}
          >
            <Plus size={13} />
            New Theme
          </button>
          {onOpenImportModal && (
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy}
              onClick={onOpenImportModal}
            >
              <Upload size={13} />
              Import .zcc
            </button>
          )}
        </div>
      </div>

      <div className="appearance-theme-grid" role="list" aria-label="Available themes">
        {themes.map((t) => {
          const isSelected = t.id === selectedTheme.id;
          const isActive = t.id === activeThemeId;
          const c = t.config.colors;
          return (
            <div
              key={t.id}
              role="listitem"
              className={`appearance-theme-card ${isSelected ? "is-selected" : ""} ${
                isActive ? "is-active" : ""
              }`}
              onClick={() => handleSelectThemeCard(t)}
            >
              <div className="appearance-theme-card-top">
                <div className="appearance-swatch-strip" aria-hidden="true">
                  <span style={{ background: c.bg_deep }} />
                  <span style={{ background: c.bg_panel }} />
                  <span style={{ background: c.bg_card }} />
                  <span style={{ background: c.accent_primary }} />
                  <span style={{ background: c.accent_secondary }} />
                </div>
                {isActive && <span className="appearance-active-pill">Active</span>}
                {t.is_builtin && <span className="appearance-builtin-pill">Preset</span>}
              </div>
              <div className="appearance-theme-card-name">{t.name}</div>
              <div className="appearance-theme-card-actions">
                {!isActive && (
                  <button
                    type="button"
                    className="btn btn-sm btn-amber"
                    disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleActivate(t.id);
                    }}
                  >
                    <Check size={12} />
                    Apply
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={busy}
                  onClick={(e) => {
                    e.stopPropagation();
                    void handleDuplicate(t.id);
                  }}
                  title="Duplicate & Customize"
                >
                  <Copy size={12} />
                  {t.is_builtin ? "Customize" : "Copy"}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={busy}
                  onClick={(e) => {
                    e.stopPropagation();
                    void handleExportTheme(t.id);
                  }}
                  title="Export theme (.zcc)"
                  aria-label={`Export ${t.name}`}
                >
                  <Download size={12} />
                </button>
                {!t.is_builtin && (
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    disabled={busy}
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleDeleteTheme(t.id, t.name);
                    }}
                    title="Delete custom theme"
                    aria-label={`Delete ${t.name}`}
                  >
                    <Trash2 size={12} />
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Interactive Schematic Preview */}
      <ThemeSchematicPreview
        config={draft.config}
        view={previewView}
        onViewChange={setPreviewView}
        selectedTarget={selectedTarget}
        onSelectTarget={handleSelectTarget}
      />

      {!isCustomEditable ? (
        <div className="appearance-builtin-banner">
          <div>
            <strong>{selectedTheme.name}</strong> is a read-only built-in preset.{" "}
            <span style={{ color: "var(--text-secondary)" }}>
              Duplicate it to customize colors, background images, typography, or Home hero labels.
            </span>
          </div>
          <button
            type="button"
            className="btn btn-amber btn-sm"
            disabled={busy}
            onClick={() => void handleDuplicate(selectedTheme.id)}
          >
            <Copy size={13} />
            Duplicate &amp; Customize
          </button>
        </div>
      ) : (
        <div className="appearance-editor-shell">
          <div className="appearance-editor-meta">
            <div className="field-group" style={{ flex: 1 }}>
              <label htmlFor="theme-name-input">Theme Name</label>
              <input
                id="theme-name-input"
                type="text"
                maxLength={60}
                value={draft.name}
                onChange={(e) => {
                  setDraft((prev) => ({ ...prev, name: e.target.value }));
                  setDirty(true);
                }}
              />
            </div>
            <div className="appearance-editor-section-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={editorSection === "colors"}
                className={`btn btn-sm ${editorSection === "colors" ? "btn-amber" : ""}`}
                onClick={() => setEditorSection("colors")}
              >
                <Palette size={13} />
                Colors
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={editorSection === "backgrounds"}
                className={`btn btn-sm ${editorSection === "backgrounds" ? "btn-amber" : ""}`}
                onClick={() => setEditorSection("backgrounds")}
              >
                <ImageIcon size={13} />
                Backgrounds
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={editorSection === "atmosphere"}
                className={`btn btn-sm ${editorSection === "atmosphere" ? "btn-amber" : ""}`}
                onClick={() => setEditorSection("atmosphere")}
              >
                <Type size={13} />
                Atmosphere &amp; Labels
              </button>
            </div>
          </div>

          {contrastIssues.length > 0 && (
            <div className="appearance-contrast-warn" role="status">
              <AlertTriangle size={14} color="var(--status-warning)" />
              <div>
                {contrastIssues.map((issue) => (
                  <div key={issue.role}>{issue.message}</div>
                ))}
              </div>
            </div>
          )}

          {editorSection === "colors" && (
            <div className="appearance-colors-grid">
              {COLOR_ROLE_META.map((roleMeta) => {
                const value = draft.config.colors[roleMeta.key];
                const focused =
                  selectedTarget?.kind === "color" && selectedTarget.role === roleMeta.key;
                return (
                  <div
                    key={roleMeta.key}
                    className={`appearance-control-card ${focused ? "is-focused" : ""}`}
                  >
                    <div className="appearance-control-header">
                      <span>{roleMeta.label}</span>
                      <span className="appearance-hex-readout">{value}</span>
                    </div>
                    <div className="appearance-control-hint">{roleMeta.hint}</div>
                    <div className="appearance-color-row">
                      <input
                        type="color"
                        aria-label={`${roleMeta.label} color picker`}
                        value={value}
                        onChange={(e) => {
                          const nextHex = e.target.value.toLowerCase();
                          updateDraftConfig((cfg) => ({
                            ...cfg,
                            colors: { ...cfg.colors, [roleMeta.key]: nextHex },
                          }));
                        }}
                      />
                      <div className="appearance-swatch-row">
                        {roleMeta.swatches.map((sw) => (
                          <button
                            key={sw}
                            type="button"
                            className={`appearance-swatch-btn ${
                              value.toLowerCase() === sw ? "is-selected" : ""
                            }`}
                            style={{ background: sw }}
                            title={sw}
                            aria-label={`Set ${roleMeta.label} to ${sw}`}
                            onClick={() =>
                              updateDraftConfig((cfg) => ({
                                ...cfg,
                                colors: { ...cfg.colors, [roleMeta.key]: sw },
                              }))
                            }
                          />
                        ))}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {editorSection === "backgrounds" && (
            <div className="appearance-backgrounds-section">
              <div className="appearance-media-note">
                <span>
                  Background image uploads and removals apply immediately to this theme.
                </span>
                {quotaHint && <span className="appearance-quota-hint">Quota: {quotaHint}</span>}
              </div>
              <div className="appearance-backgrounds-grid">
                {BACKGROUND_SLOTS_META.map(({ slot, label, desc }) => {
                  const slotCfg = draft.config.backgrounds[slot];
                  const isFocused = focusedSlot === slot;
                  const slotBusy = uploadingSlot === slot;
                  return (
                    <div
                      key={slot}
                      className={`appearance-control-card ${isFocused ? "is-focused" : ""}`}
                      onClick={() => setFocusedSlot(slot)}
                    >
                      <div className="appearance-control-header">
                        <span>{label}</span>
                        {slotCfg.image_url && (
                          <span className="appearance-active-pill">Image Set</span>
                        )}
                      </div>
                      <div className="appearance-control-hint">{desc}</div>

                      <div className="appearance-bg-actions">
                        <input
                          ref={(el) => {
                            fileInputsRef.current[slot] = el;
                          }}
                          type="file"
                          accept="image/*"
                          style={{ display: "none" }}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = "";
                            if (f) {
                              void handleUploadSlotBackground(slot, f);
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={uploadsDisabledByAdmin || slotBusy || busy}
                          title={uploadsDisabledByAdmin ? uploadDisabledTooltip : `Upload ${label}`}
                          onClick={() => fileInputsRef.current[slot]?.click()}
                        >
                          <Upload size={12} />
                          {slotBusy ? "Uploading..." : "Upload Image"}
                        </button>
                        {slotCfg.image_url && (
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            disabled={slotBusy || busy}
                            onClick={() => void handleClearSlotBackground(slot)}
                          >
                            <Trash2 size={12} />
                            Clear
                          </button>
                        )}
                      </div>

                      <div className="appearance-slot-sliders">
                        <label className="appearance-slider-row">
                          <span>Fallback Color</span>
                          <input
                            type="color"
                            aria-label={`${label} fallback color`}
                            value={slotCfg.fallback_color}
                            onChange={(e) => {
                              const nextHex = e.target.value.toLowerCase();
                              updateDraftConfig((cfg) => ({
                                ...cfg,
                                backgrounds: {
                                  ...cfg.backgrounds,
                                  [slot]: { ...cfg.backgrounds[slot], fallback_color: nextHex },
                                },
                              }));
                            }}
                          />
                        </label>
                        <label className="appearance-slider-row">
                          <span>Dim Overlay ({Math.round(slotCfg.dim_opacity * 100)}%)</span>
                          <input
                            type="range"
                            min={0}
                            max={95}
                            value={Math.round(slotCfg.dim_opacity * 100)}
                            onChange={(e) => {
                              const dim = Number(e.target.value) / 100;
                              updateDraftConfig((cfg) => ({
                                ...cfg,
                                backgrounds: {
                                  ...cfg.backgrounds,
                                  [slot]: { ...cfg.backgrounds[slot], dim_opacity: dim },
                                },
                              }));
                            }}
                          />
                        </label>
                        <label className="appearance-slider-row">
                          <span>Blur ({slotCfg.blur_px}px)</span>
                          <input
                            type="range"
                            min={0}
                            max={16}
                            value={slotCfg.blur_px}
                            onChange={(e) => {
                              const blurPx = Number(e.target.value);
                              updateDraftConfig((cfg) => ({
                                ...cfg,
                                backgrounds: {
                                  ...cfg.backgrounds,
                                  [slot]: { ...cfg.backgrounds[slot], blur_px: blurPx },
                                },
                              }));
                            }}
                          />
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {editorSection === "atmosphere" && (
            <div className="appearance-atmosphere-grid">
              <div className="appearance-control-card">
                <div className="appearance-control-header">
                  <span>Typography &amp; Geometry</span>
                </div>
                <div className="appearance-slot-sliders">
                  <label className="appearance-slider-row">
                    <span>
                      Card Surface Opacity ({Math.round(draft.config.atmosphere.card_opacity * 100)}%)
                    </span>
                    <input
                      type="range"
                      min={55}
                      max={100}
                      value={Math.round(draft.config.atmosphere.card_opacity * 100)}
                      onChange={(e) => {
                        const alpha = Number(e.target.value) / 100;
                        updateDraftConfig((cfg) => ({
                          ...cfg,
                          atmosphere: { ...cfg.atmosphere, card_opacity: alpha },
                        }));
                      }}
                    />
                  </label>
                  <div className="field-group">
                    <label>Typography Preset</label>
                    <div className="appearance-seg-group">
                      {(
                        [
                          ["tech_sans", "Tech Sans"],
                          ["fantasy_serif", "Fantasy Serif"],
                          ["soft_sans", "Soft Sans"],
                        ] as Array<[ThemeFontPreset, string]>
                      ).map(([id, text]) => (
                        <button
                          key={id}
                          type="button"
                          className={`btn btn-sm ${
                            draft.config.atmosphere.font_preset === id ? "btn-amber" : ""
                          }`}
                          onClick={() =>
                            updateDraftConfig((cfg) => ({
                              ...cfg,
                              atmosphere: { ...cfg.atmosphere, font_preset: id },
                            }))
                          }
                        >
                          {text}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="field-group">
                    <label>Corner Radius</label>
                    <div className="appearance-seg-group">
                      {(
                        [
                          ["sharp", "Sharp"],
                          ["balanced", "Balanced"],
                          ["soft", "Soft"],
                        ] as Array<[ThemeRadiusPreset, string]>
                      ).map(([id, text]) => (
                        <button
                          key={id}
                          type="button"
                          className={`btn btn-sm ${
                            draft.config.atmosphere.radius_preset === id ? "btn-amber" : ""
                          }`}
                          onClick={() =>
                            updateDraftConfig((cfg) => ({
                              ...cfg,
                              atmosphere: { ...cfg.atmosphere, radius_preset: id },
                            }))
                          }
                        >
                          {text}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              <div className="appearance-control-card">
                <div className="appearance-control-header">
                  <span>Home Hero Labels &amp; Icon</span>
                </div>
                <div className="appearance-slot-sliders">
                  <div className="field-group">
                    <label htmlFor="theme-hero-title-input">Hero Title (max 32)</label>
                    <input
                      id="theme-hero-title-input"
                      type="text"
                      maxLength={32}
                      value={draft.config.labels.home_title}
                      onChange={(e) =>
                        updateDraftConfig((cfg) => ({
                          ...cfg,
                          labels: { ...cfg.labels, home_title: e.target.value },
                        }))
                      }
                    />
                  </div>
                  <div className="field-group">
                    <label htmlFor="theme-hero-sub-input">Hero Subtitle (max 160)</label>
                    <textarea
                      id="theme-hero-sub-input"
                      rows={2}
                      maxLength={160}
                      value={draft.config.labels.home_subtitle}
                      onChange={(e) =>
                        updateDraftConfig((cfg) => ({
                          ...cfg,
                          labels: { ...cfg.labels, home_subtitle: e.target.value },
                        }))
                      }
                    />
                  </div>
                  <div className="field-group">
                    <label>Hero Icon</label>
                    <div className="appearance-icon-grid">
                      {THEME_HERO_ICON_OPTIONS.map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          className={`btn btn-sm ${
                            draft.config.labels.home_icon === opt.id ? "btn-amber" : ""
                          }`}
                          title={opt.label}
                          aria-label={`Hero icon ${opt.label}`}
                          onClick={() =>
                            updateDraftConfig((cfg) => ({
                              ...cfg,
                              labels: { ...cfg.labels, home_icon: opt.id },
                            }))
                          }
                        >
                          <ThemeHeroIconGlyph icon={opt.id} size={14} />
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Save / Discard / Live Preview Footer */}
          <div className="appearance-editor-footer">
            <label className="appearance-live-toggle">
              <input
                type="checkbox"
                checked={livePreview}
                onChange={(e) => setLivePreview(e.target.checked)}
              />
              <Eye size={13} />
              <span>Live Preview</span>
            </label>
            <div className="appearance-footer-btns">
              <button
                type="button"
                className="btn btn-sm"
                disabled={!dirty || busy}
                onClick={handleDiscard}
              >
                <RotateCcw size={13} />
                Discard
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!dirty || busy}
                onClick={() => void handleSave(false)}
              >
                <Save size={13} />
                Save
              </button>
              <button
                type="button"
                className="btn btn-sm btn-amber"
                disabled={busy || (!dirty && draft.id === activeThemeId)}
                onClick={() => void handleSave(true)}
              >
                <Sparkles size={13} />
                Save &amp; Apply
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
