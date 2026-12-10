import React from "react";
import type {
  ModelProfile,
  Phase4BudgetReport,
  ProseAutoSensitivity,
} from "../../types";
import type { ActorSamplerContext } from "./proseDiagnosticsHelpers";
import { formatTokenCount } from "./contextHealthHelpers";

export interface ProseVarietyAutoModalConfig {
  autoModeEnabled: boolean;
  autoSensitivity: ProseAutoSensitivity;
  activeAutoHintIds?: ReadonlySet<string>;
  isUpdatingSettings?: boolean;
  diagnosticsRefreshNonce?: number;
  actorProfile?: ModelProfile | null;
  actorSamplerContext?: ActorSamplerContext | null;
  onToggleAutoMode?: (enabled: boolean) => void;
  onChangeSensitivity?: (sensitivity: ProseAutoSensitivity) => void;
  onUnmuteSnooze?: (hintId: string) => void;
}

export const ZoneBreakdownBar: React.FC<{
  report: Phase4BudgetReport;
  completionTokens: number;
}> = ({ report, completionTokens }) => {
  const segments = [
    { key: "z1", label: "Zone 1 Static", tokens: report.zone1_tokens, color: "#38bdf8" },
    { key: "z2", label: "Zone 2 Episodic", tokens: report.zone2_tokens, color: "#a78bfa" },
    { key: "z3", label: "Zone 3 Working Mem", tokens: report.zone3_tokens, color: "#10b981" },
    { key: "z4", label: "Zone 4 Ephemeral/RAG", tokens: report.zone4_tokens, color: "#f59e0b" },
    { key: "out", label: "Output", tokens: completionTokens, color: "#94a3b8" },
  ];
  const total = segments.reduce((acc, s) => acc + s.tokens, 0);
  if (total <= 0) return null;

  return (
    <div className="context-health-zones">
      <div className="context-health-zones-bar" aria-label="Phase 4 4-zone token distribution">
        {segments.map((seg) =>
          seg.tokens > 0 ? (
            <div
              key={seg.key}
              className="context-health-zone-seg"
              style={{
                width: `${(seg.tokens / total) * 100}%`,
                background: seg.color,
              }}
              title={`${seg.label}: ~${formatTokenCount(seg.tokens)} tok (${Math.round((seg.tokens / total) * 100)}%)`}
            />
          ) : null
        )}
      </div>
      <div className="context-health-zones-legend">
        {segments.map((seg) => (
          <span key={seg.key} className="context-health-zone-item">
            <span
              className="context-health-zone-swatch"
              style={{ background: seg.color }}
              aria-hidden="true"
            />
            <span>{seg.label}:</span>
            <strong>{formatTokenCount(seg.tokens)}</strong>
          </span>
        ))}
      </div>
    </div>
  );
};
