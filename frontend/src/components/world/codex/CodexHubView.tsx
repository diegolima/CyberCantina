import React from "react";
import {
  Compass,
  Gem,
  MapPin,
  ScrollText,
  Shield,
  Skull,
  UserCheck,
} from "lucide-react";
import type { MechanicsTopicId } from "../../../types";
import {
  MECHANICS_SECTION_META,
  type CodexSectionId,
  type CodexSectionMeta,
} from "../codexHelpers";
import {
  MECHANICS_ARTICLES,
  MECHANICS_SUBCATEGORIES,
} from "../mechanics/mechanicsCatalog";

const SECTION_ICON: Record<CodexSectionId, React.ReactNode> = {
  history_culture: <ScrollText size={16} color="var(--accent-emerald)" />,
  factions_figures: <Shield size={16} color="var(--accent-violet)" />,
  locations: <MapPin size={16} color="var(--accent-cyan)" />,
  items_artifacts: <Gem size={16} color="var(--accent-amber)" />,
  major_characters: <UserCheck size={16} color="var(--accent-cyan)" />,
  rumors_threats: <Skull size={16} color="var(--accent-amber)" />,
  mechanics: <Compass size={16} color="var(--accent-cyan)" />,
};

export interface CodexHubSectionCardItem {
  sec: CodexSectionMeta;
  count: number;
  countText: string;
  invalidCount: number;
  preview: string[];
  disabled: boolean;
}

export interface CodexHubViewProps {
  hubSectionData: CodexHubSectionCardItem[];
  canEditWorldLore: boolean;
  onOpenSection: (secId: CodexSectionId) => void;
  onOpenMechanicsTopic: (topicId: MechanicsTopicId) => void;
}

export const CodexHubView: React.FC<CodexHubViewProps> = ({
  hubSectionData,
  canEditWorldLore,
  onOpenSection,
  onOpenMechanicsTopic,
}) => (
  <>
    <div className="codex-hub-grid">
      {hubSectionData.map(({ sec, countText, invalidCount, preview, disabled }) => (
        <button
          key={sec.id}
          type="button"
          className={`codex-hub-card ${disabled ? "is-disabled" : ""}`}
          disabled={disabled}
          aria-disabled={disabled}
          onClick={() => onOpenSection(sec.id)}
          style={
            {
              "--codex-card-accent": sec.accentColor,
            } as React.CSSProperties
          }
        >
          <div className="codex-hub-card-head">
            <div className="codex-hub-card-title-wrap">
              {SECTION_ICON[sec.id]}
              <span className="codex-hub-card-title">{sec.label}</span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              {invalidCount > 0 && canEditWorldLore && (
                <span
                  className="codex-invalid-badge"
                  title={`${invalidCount} incomplete entry/entries`}
                >
                  !{invalidCount}
                </span>
              )}
              <span className="badge codex-hub-count">{countText}</span>
            </div>
          </div>
          <p className="codex-hub-card-desc">
            {disabled ? "Available during an active campaign." : sec.description}
          </p>
          <div className="codex-hub-card-preview">
            {disabled ? (
              <span className="codex-muted-note">Campaign only</span>
            ) : preview.length === 0 ? (
              <span className="codex-muted-note">No entries yet</span>
            ) : (
              preview.map((title, i) => (
                <span
                  key={`${sec.id}-prev-${i}`}
                  className={`codex-preview-chip ${
                    title === "Untitled Entry" ? "is-untitled" : ""
                  }`}
                >
                  {title}
                </span>
              ))
            )}
          </div>
        </button>
      ))}
    </div>

    {/* System Reference Shelf (visibly separated from world canon) */}
    <div className="codex-hub-shelf">
      <button
        type="button"
        className="codex-hub-shelf-main"
        onClick={() => onOpenSection("mechanics")}
      >
        <div className="codex-hub-shelf-head">
          <div className="codex-hub-card-title-wrap">
            {SECTION_ICON.mechanics}
            <span className="codex-hub-card-title">{MECHANICS_SECTION_META.label}</span>
            <span className="badge codex-badge--location">Reference</span>
          </div>
          <span className="badge codex-hub-count">
            {MECHANICS_SUBCATEGORIES.length} topics · {MECHANICS_ARTICLES.length} guides
          </span>
        </div>
        <p className="codex-hub-card-desc">{MECHANICS_SECTION_META.description}</p>
      </button>
      <div className="codex-hub-shelf-chips">
        {MECHANICS_SUBCATEGORIES.map((subcat) => {
          const firstArticle = MECHANICS_ARTICLES.find(
            (a) => a.subcategoryId === subcat.id
          );
          if (!firstArticle) return null;
          return (
            <button
              key={subcat.id}
              type="button"
              className="codex-hub-shelf-chip"
              onClick={() => onOpenMechanicsTopic(firstArticle.id)}
            >
              {subcat.shortLabel}
            </button>
          );
        })}
      </div>
    </div>
  </>
);
