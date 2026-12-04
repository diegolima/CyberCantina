import React from "react";
import { ArrowRight, Sparkles, Upload, X } from "lucide-react";
import type { WorldGlobalRules } from "../../../types";

export function renderWorldUnsupportedActions(params: {
  key: string;
  value: unknown;
  globalRules: WorldGlobalRules;
  onMigrateWorldRuleText: (
    key: string,
    targetField: "tone" | "tech_or_magic_rules",
    text: string,
    deleteAfter: boolean
  ) => void;
}): React.ReactNode {
  const { key, value, globalRules, onMigrateWorldRuleText } = params;
  if (typeof value !== "string") return null;
  if (
    key === "global_rules.narrative_style" ||
    key === "global_rules.sensory_profile"
  ) {
    return (
      <>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => onMigrateWorldRuleText(key, "tone", value, false)}
          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
        >
          <ArrowRight size={13} />
          {globalRules.tone.trim() ? "Append to Tone" : "Copy to Tone"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => onMigrateWorldRuleText(key, "tone", value, true)}
          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
        >
          <ArrowRight size={13} />
          Move to Tone &amp; Delete
        </button>
      </>
    );
  }
  if (key === "global_rules.taboos_and_limits") {
    return (
      <>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() =>
            onMigrateWorldRuleText(key, "tech_or_magic_rules", value, false)
          }
          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
        >
          <ArrowRight size={13} />
          {globalRules.tech_or_magic_rules.trim()
            ? "Append to World Rules"
            : "Copy to World Rules"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() =>
            onMigrateWorldRuleText(key, "tech_or_magic_rules", value, true)
          }
          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
        >
          <ArrowRight size={13} />
          Move to World Rules &amp; Delete
        </button>
      </>
    );
  }
  return null;
}

export interface WorldInspectorSubModalsProps {
  showExportDialog: boolean;
  exportingWorld: boolean;
  exportIncludeChars: boolean;
  exportIncludeMedia: boolean;
  onCloseExport: () => void;
  onChangeExportIncludeChars: (val: boolean) => void;
  onChangeExportIncludeMedia: (val: boolean) => void;
  onExecuteExport: () => void;
  showReimagineModal: boolean;
  reimagining: boolean;
  reimagineError: string | null;
  reimagineDescription: string;
  reimagineCount: number;
  locationsWithLoreCount: number;
  worldName: string;
  worldGenre: string;
  onCloseReimagine: () => void;
  onChangeReimagineDescription: (val: string) => void;
  onChangeReimagineCount: (count: number) => void;
  onExecuteReimagine: () => void;
}

export const WorldInspectorSubModals: React.FC<WorldInspectorSubModalsProps> = ({
  showExportDialog,
  exportingWorld,
  exportIncludeChars,
  exportIncludeMedia,
  onCloseExport,
  onChangeExportIncludeChars,
  onChangeExportIncludeMedia,
  onExecuteExport,
  showReimagineModal,
  reimagining,
  reimagineError,
  reimagineDescription,
  reimagineCount,
  locationsWithLoreCount,
  worldName,
  worldGenre,
  onCloseReimagine,
  onChangeReimagineDescription,
  onChangeReimagineCount,
  onExecuteReimagine,
}) => (
  <>
    {showExportDialog && (
      <div
        className="modal-backdrop"
        style={{ zIndex: 1200 }}
        onClick={() => !exportingWorld && onCloseExport()}
      >
        <div
          className="modal-panel"
          style={{ width: "min(420px, 92vw)" }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="modal-header">
            <span
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                color: "var(--accent-cyan)",
              }}
            >
              <Upload size={16} />
              Export World (.zcc)
            </span>
            <button
              type="button"
              className="btn"
              disabled={exportingWorld}
              onClick={onCloseExport}
            >
              <X size={14} />
            </button>
          </div>
          <div
            className="modal-body"
            style={{ display: "flex", flexDirection: "column", gap: 12 }}
          >
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: "0.84rem",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={exportIncludeChars}
                onChange={(e) => onChangeExportIncludeChars(e.target.checked)}
              />
              <span>Include resident characters belonging to this world</span>
            </label>
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: "0.84rem",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={exportIncludeMedia}
                onChange={(e) => onChangeExportIncludeMedia(e.target.checked)}
              />
              <span>Include world media files</span>
            </label>
          </div>
          <div className="modal-footer">
            <button
              type="button"
              className="btn"
              disabled={exportingWorld}
              onClick={onCloseExport}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-cyan"
              disabled={exportingWorld}
              onClick={onExecuteExport}
            >
              <Upload size={14} />
              {exportingWorld ? "Exporting..." : "Download .zcc"}
            </button>
          </div>
        </div>
      </div>
    )}

    {showReimagineModal && (
      <div
        className="modal-backdrop"
        style={{ zIndex: 1200 }}
        onClick={() => !reimagining && onCloseReimagine()}
      >
        <div
          className="modal-panel"
          style={{ width: "min(620px, 95vw)" }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="modal-header">
            <span
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                color: "var(--accent-purple, #c084fc)",
              }}
            >
              <Sparkles size={18} />
              Re-imagine Spatial Map with AI
            </span>
            <button
              type="button"
              className="btn"
              disabled={reimagining}
              onClick={onCloseReimagine}
            >
              <X size={15} />
            </button>
          </div>

          <div
            className="modal-body"
            style={{ display: "flex", flexDirection: "column", gap: 14 }}
          >
            <div
              style={{
                fontSize: "0.78rem",
                color: "var(--text-secondary)",
                background: "var(--bg-card)",
                padding: "10px 14px",
                borderRadius: 6,
                border: "1px solid var(--border-subtle)",
                lineHeight: 1.5,
              }}
            >
              Describe your desired layout, locations, or spatial atmosphere for{" "}
              <strong>{worldName}</strong> ({worldGenre}). The AI will regenerate the interconnected locations and passages to match your vision while preserving existing world rules and lore.
            </div>

            {reimagineError && (
              <div
                style={{
                  color: "var(--accent-rose)",
                  fontSize: "0.82rem",
                  background: "rgba(244, 63, 94, 0.1)",
                  padding: "8px 12px",
                  borderRadius: 6,
                }}
              >
                {reimagineError}
              </div>
            )}

            <div className="field-group">
              <label>Desired Map Vision & Spatial Layout</label>
              <textarea
                className="field-textarea"
                rows={4}
                placeholder="e.g. A multi-level subterranean bunker: a fortified decontamination airlock at the surface, branching down via service elevator to an overgrown hydroponics lab, a humming power core, and a flooded sub-level tunnel..."
                value={reimagineDescription}
                onChange={(e) => onChangeReimagineDescription(e.target.value)}
                disabled={reimagining}
                autoFocus
              />
            </div>

            <div className="field-group">
              <label>Target Location Count (3–8)</label>
              <input
                type="number"
                className="field-input"
                min={3}
                max={8}
                value={reimagineCount}
                onChange={(e) =>
                  onChangeReimagineCount(
                    Math.max(3, Math.min(8, parseInt(e.target.value, 10) || 4))
                  )
                }
                disabled={reimagining}
              />
            </div>

            <div style={{ fontSize: "0.74rem", color: "var(--text-muted)" }}>
              Note: Regenerating the map replaces current draft locations and passages with the newly synthesized spatial topology. World rules, overview, existing location containers, and world-level lore entries remain intact.
            </div>

            {locationsWithLoreCount > 0 && (
              <div
                style={{
                  fontSize: "0.75rem",
                  color: "#fde68a",
                  background: "rgba(245, 158, 11, 0.12)",
                  border: "1px solid rgba(245, 158, 11, 0.4)",
                  borderRadius: 6,
                  padding: "8px 12px",
                }}
              >
                <strong>Warning:</strong> Replacing the map will discard{" "}
                <strong>{locationsWithLoreCount}</strong> location-attached lore entry/entries on your current locations.
              </div>
            )}
          </div>

          <div
            className="modal-footer"
            style={{
              display: "flex",
              justifyContent: "flex-end",
              gap: 8,
              padding: "12px 16px",
              borderTop: "1px solid var(--border-subtle)",
            }}
          >
            <button
              type="button"
              className="btn"
              disabled={reimagining}
              onClick={onCloseReimagine}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-purple"
              disabled={reimagining || !reimagineDescription.trim()}
              onClick={onExecuteReimagine}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <Sparkles size={14} />
              {reimagining ? "Re-imagining Map..." : "Regenerate Map"}
            </button>
          </div>
        </div>
      </div>
    )}
  </>
);
