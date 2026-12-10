import React from "react";
import { Settings } from "lucide-react";
import type { ProseFindingImpactItem } from "../../../types";
import {
  formatBeforeAfterRate,
  getImpactStatusLabel,
  getImpactVerdictMeta,
} from "../proseDiagnosticsHelpers";

export interface ProseGuidanceImpactPanelProps {
  impacts: readonly ProseFindingImpactItem[];
  onOpenSettings?: () => void;
}

export const ProseGuidanceImpactPanel: React.FC<
  ProseGuidanceImpactPanelProps
> = ({ impacts, onOpenSettings }) => {
  if (!impacts || impacts.length === 0) return null;

  return (
    <div className="prose-impact-section">
      <div className="prose-diag-section-title">
        Guidance Effectiveness ({impacts.length})
      </div>
      <div className="prose-impact-list">
        {impacts.map((item) => {
          const verdictMeta = getImpactVerdictMeta(item.verdict);
          const statusLabel = getImpactStatusLabel(
            item.status,
            item.cooldown_remaining_turns
          );
          return (
            <div key={item.hint_id} className="prose-impact-card">
              <div className="prose-impact-card-top">
                <div className="prose-impact-term">
                  <span
                    className={`prose-guidance-source-tag${
                      item.source === "auto" ? " is-auto" : ""
                    }`}
                  >
                    {item.source === "auto" ? "Auto" : "Manual"}
                  </span>
                  <span className="prose-impact-label">{item.label}</span>
                  <span
                    className={`prose-impact-status is-${item.status}`}
                  >
                    {statusLabel}
                  </span>
                </div>
                <span
                  className={`prose-impact-verdict ${verdictMeta.className}`}
                >
                  {verdictMeta.label}
                </span>
              </div>

              <div className="prose-impact-meta">
                <span>{formatBeforeAfterRate(item)}</span>
                {item.guided_turn_depths.length > 0 && (
                  <span>
                    Guided on {item.guided_turn_depths.length} turn
                    {item.guided_turn_depths.length === 1 ? "" : "s"}
                  </span>
                )}
                {item.verdict === "low_effect" && onOpenSettings && (
                  <button
                    type="button"
                    className="prose-impact-samplers-btn"
                    onClick={onOpenSettings}
                  >
                    <Settings size={11} aria-hidden="true" />
                    <span>Try Actor Samplers (DRY/XTC)</span>
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
