import React from "react";
import { Image as ImageIcon, Layout, MessageSquare } from "lucide-react";
import type { ThemeBackgroundSlot, ThemeConfig } from "../../types";
import { ThemeHeroIconGlyph } from "../shared/ThemeHeroIconGlyph";

export type SchematicTarget =
  | { kind: "color"; role: "bg_deep" | "bg_panel" | "bg_card" | "border_subtle" | "accent_primary" | "accent_secondary" }
  | { kind: "background"; slot: ThemeBackgroundSlot }
  | { kind: "labels" };

export interface ThemeSchematicPreviewProps {
  config: ThemeConfig;
  view: "home" | "campaign";
  onViewChange: (view: "home" | "campaign") => void;
  selectedTarget: SchematicTarget | null;
  onSelectTarget: (target: SchematicTarget) => void;
}

function isTargetSelected(
  selected: SchematicTarget | null,
  candidate: SchematicTarget
): boolean {
  if (!selected || selected.kind !== candidate.kind) return false;
  if (selected.kind === "color" && candidate.kind === "color") {
    return selected.role === candidate.role;
  }
  if (selected.kind === "background" && candidate.kind === "background") {
    return selected.slot === candidate.slot;
  }
  return true;
}

const FONT_PREVIEW_STACKS: Record<ThemeConfig["atmosphere"]["font_preset"], string> = {
  tech_sans: '"Inter", sans-serif',
  fantasy_serif: 'Georgia, "Palatino Linotype", serif',
  soft_sans: '"Quicksand", "Nunito", "Inter", sans-serif',
};

const RADIUS_PREVIEW_PX: Record<ThemeConfig["atmosphere"]["radius_preset"], number> = {
  sharp: 3,
  balanced: 6,
  soft: 12,
};

export const ThemeSchematicPreview: React.FC<ThemeSchematicPreviewProps> = ({
  config,
  view,
  onViewChange,
  selectedTarget,
  onSelectTarget,
}) => {
  const { colors, backgrounds, atmosphere, labels } = config;
  const displayFont = FONT_PREVIEW_STACKS[atmosphere.font_preset];
  const cardRadius = RADIUS_PREVIEW_PX[atmosphere.radius_preset];
  const cardAlpha = Math.max(0.55, Math.min(1, atmosphere.card_opacity));

  const renderBgBadge = (slot: ThemeBackgroundSlot, title: string) => {
    const slotCfg = backgrounds[slot];
    const active = isTargetSelected(selectedTarget, { kind: "background", slot });
    return (
      <button
        type="button"
        className={`theme-schematic-hotspot-pill ${active ? "is-selected" : ""}`}
        onClick={(e) => {
          e.stopPropagation();
          onSelectTarget({ kind: "background", slot });
        }}
        title={`Edit ${title} background`}
      >
        <ImageIcon size={10} />
        <span>{slotCfg.image_url ? `${title} (Image)` : `${title} BG`}</span>
      </button>
    );
  };

  return (
    <div className="theme-schematic-wrap">
      <div className="theme-schematic-toolbar">
        <span className="theme-schematic-caption">
          Click any region below to customize it
        </span>
        <div className="theme-schematic-view-tabs" role="tablist" aria-label="Preview view">
          <button
            type="button"
            role="tab"
            aria-selected={view === "home"}
            className={`theme-schematic-view-btn ${view === "home" ? "active" : ""}`}
            onClick={() => onViewChange("home")}
          >
            <Layout size={12} />
            Home
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === "campaign"}
            className={`theme-schematic-view-btn ${view === "campaign" ? "active" : ""}`}
            onClick={() => onViewChange("campaign")}
          >
            <MessageSquare size={12} />
            Campaign
          </button>
        </div>
      </div>

      {view === "home" ? (
        <div
          className={`theme-schematic-stage ${
            isTargetSelected(selectedTarget, { kind: "color", role: "bg_deep" })
              ? "is-selected"
              : ""
          }`}
          style={{ background: backgrounds.home_bg.image_url ? backgrounds.home_bg.fallback_color : colors.bg_deep }}
          onClick={() => onSelectTarget({ kind: "color", role: "bg_deep" })}
        >
          {backgrounds.home_bg.image_url && (
            <div
              className="theme-schematic-bg-layer"
              style={{
                backgroundImage: `url(${backgrounds.home_bg.image_url})`,
                filter: backgrounds.home_bg.blur_px > 0 ? `blur(${Math.min(6, backgrounds.home_bg.blur_px)}px)` : undefined,
              }}
            >
              <div
                className="theme-schematic-bg-scrim"
                style={{
                  background: backgrounds.home_bg.fallback_color,
                  opacity: backgrounds.home_bg.dim_opacity,
                }}
              />
            </div>
          )}

          <div className="theme-schematic-home-content">
            <div
              className={`theme-schematic-navbar ${
                isTargetSelected(selectedTarget, { kind: "color", role: "bg_panel" })
                  ? "is-selected"
                  : ""
              }`}
              style={{
                background: colors.bg_panel,
                borderBottomColor: colors.border_subtle,
              }}
              onClick={(e) => {
                e.stopPropagation();
                onSelectTarget({ kind: "color", role: "bg_panel" });
              }}
            >
              <span className="theme-schematic-brand" style={{ fontFamily: displayFont }}>
                CYBERCANTINA
              </span>
              <div className="theme-schematic-nav-pills">
                {renderBgBadge("home_bg", "Home")}
                <button
                  type="button"
                  className={`theme-schematic-dot-btn ${
                    isTargetSelected(selectedTarget, { kind: "color", role: "accent_secondary" })
                      ? "is-selected"
                      : ""
                  }`}
                  style={{ borderColor: colors.accent_secondary, color: colors.accent_secondary }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onSelectTarget({ kind: "color", role: "accent_secondary" });
                  }}
                  title="Secondary Accent"
                >
                  Secondary
                </button>
              </div>
            </div>

            <div
              className={`theme-schematic-hero ${
                isTargetSelected(selectedTarget, { kind: "labels" }) ? "is-selected" : ""
              }`}
              onClick={(e) => {
                e.stopPropagation();
                onSelectTarget({ kind: "labels" });
              }}
            >
              <div className="theme-schematic-hero-title" style={{ fontFamily: displayFont }}>
                <ThemeHeroIconGlyph
                  icon={labels.home_icon}
                  size={16}
                  color={colors.accent_primary}
                />
                <span>{labels.home_title || "Control Deck"}</span>
              </div>
              <div className="theme-schematic-hero-sub">
                {labels.home_subtitle}
              </div>
            </div>

            <div className="theme-schematic-cards-row">
              {["Personas", "Characters", "Worlds", "Campaigns"].map((cardTitle, idx) => (
                <div
                  key={cardTitle}
                  className={`theme-schematic-card ${
                    isTargetSelected(selectedTarget, { kind: "color", role: "bg_card" })
                      ? "is-selected"
                      : ""
                  }`}
                  style={{
                    backgroundColor: colors.bg_card,
                    opacity: cardAlpha,
                    borderColor: idx === 0 ? colors.accent_primary : colors.border_subtle,
                    borderRadius: cardRadius,
                  }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onSelectTarget({ kind: "color", role: "bg_card" });
                  }}
                >
                  <span style={{ fontFamily: displayFont }}>{cardTitle}</span>
                  <button
                    type="button"
                    className={`theme-schematic-accent-chip ${
                      isTargetSelected(selectedTarget, {
                        kind: "color",
                        role: idx % 2 === 0 ? "accent_primary" : "accent_secondary",
                      })
                        ? "is-selected"
                        : ""
                    }`}
                    style={{
                      background: idx % 2 === 0 ? colors.accent_primary : colors.accent_secondary,
                    }}
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelectTarget({
                        kind: "color",
                        role: idx % 2 === 0 ? "accent_primary" : "accent_secondary",
                      });
                    }}
                  >
                    {idx % 2 === 0 ? "Primary" : "Secondary"}
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div
          className="theme-schematic-stage theme-schematic-campaign-grid"
          style={{ background: colors.bg_deep }}
        >
          {/* Left Pane */}
          <div
            className={`theme-schematic-pane ${
              isTargetSelected(selectedTarget, {
                kind: "background",
                slot: "campaign_left_pane_bg",
              })
                ? "is-selected"
                : ""
            }`}
            style={{
              background: colors.bg_panel,
              borderRightColor: colors.border_subtle,
            }}
            onClick={() =>
              onSelectTarget({ kind: "background", slot: "campaign_left_pane_bg" })
            }
          >
            {backgrounds.campaign_left_pane_bg.image_url && (
              <div
                className="theme-schematic-bg-layer"
                style={{
                  backgroundImage: `url(${backgrounds.campaign_left_pane_bg.image_url})`,
                }}
              >
                <div
                  className="theme-schematic-bg-scrim"
                  style={{
                    background: backgrounds.campaign_left_pane_bg.fallback_color,
                    opacity: backgrounds.campaign_left_pane_bg.dim_opacity,
                  }}
                />
              </div>
            )}
            <div className="theme-schematic-pane-inner">
              {renderBgBadge("campaign_left_pane_bg", "Left")}
              <div
                className="theme-schematic-mini-box"
                style={{
                  background: colors.bg_card,
                  borderColor: colors.border_subtle,
                  borderRadius: cardRadius,
                }}
              >
                Sidebar
              </div>
            </div>
          </div>

          {/* Center Chat Stage */}
          <div
            className={`theme-schematic-pane theme-schematic-pane--center ${
              isTargetSelected(selectedTarget, {
                kind: "background",
                slot: "campaign_chat_bg",
              })
                ? "is-selected"
                : ""
            }`}
            style={{ background: colors.bg_deep }}
            onClick={() =>
              onSelectTarget({ kind: "background", slot: "campaign_chat_bg" })
            }
          >
            {backgrounds.campaign_chat_bg.image_url && (
              <div
                className="theme-schematic-bg-layer"
                style={{
                  backgroundImage: `url(${backgrounds.campaign_chat_bg.image_url})`,
                }}
              >
                <div
                  className="theme-schematic-bg-scrim"
                  style={{
                    background: backgrounds.campaign_chat_bg.fallback_color,
                    opacity: backgrounds.campaign_chat_bg.dim_opacity,
                  }}
                />
              </div>
            )}
            <div className="theme-schematic-pane-inner">
              {renderBgBadge("campaign_chat_bg", "Chat")}
              <div
                className="theme-schematic-turn-bubble"
                style={{
                  backgroundColor: colors.bg_card,
                  opacity: cardAlpha,
                  borderColor: colors.border_subtle,
                  borderRadius: cardRadius,
                }}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectTarget({ kind: "color", role: "bg_card" });
                }}
              >
                <span style={{ color: colors.accent_primary, fontWeight: 700, fontSize: "0.68rem" }}>
                  Turn Bubble
                </span>
                <span style={{ fontSize: "0.66rem", color: "#cbd5e1" }}>
                  Card opacity &amp; borders apply here
                </span>
              </div>
              <button
                type="button"
                className={`theme-schematic-border-pill ${
                  isTargetSelected(selectedTarget, { kind: "color", role: "border_subtle" })
                    ? "is-selected"
                    : ""
                }`}
                style={{ borderColor: colors.border_subtle }}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectTarget({ kind: "color", role: "border_subtle" });
                }}
              >
                Border Tone
              </button>
            </div>
          </div>

          {/* Right Inspector Pane */}
          <div
            className={`theme-schematic-pane ${
              isTargetSelected(selectedTarget, {
                kind: "background",
                slot: "campaign_right_pane_bg",
              })
                ? "is-selected"
                : ""
            }`}
            style={{
              background: colors.bg_panel,
              borderLeftColor: colors.border_subtle,
            }}
            onClick={() =>
              onSelectTarget({ kind: "background", slot: "campaign_right_pane_bg" })
            }
          >
            {backgrounds.campaign_right_pane_bg.image_url && (
              <div
                className="theme-schematic-bg-layer"
                style={{
                  backgroundImage: `url(${backgrounds.campaign_right_pane_bg.image_url})`,
                }}
              >
                <div
                  className="theme-schematic-bg-scrim"
                  style={{
                    background: backgrounds.campaign_right_pane_bg.fallback_color,
                    opacity: backgrounds.campaign_right_pane_bg.dim_opacity,
                  }}
                />
              </div>
            )}
            <div className="theme-schematic-pane-inner">
              {renderBgBadge("campaign_right_pane_bg", "Right")}
              <div
                className="theme-schematic-mini-box"
                style={{
                  background: colors.bg_card,
                  borderColor: colors.border_subtle,
                  borderRadius: cardRadius,
                }}
              >
                Inspector
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
