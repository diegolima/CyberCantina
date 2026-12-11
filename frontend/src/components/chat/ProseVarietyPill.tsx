import React from "react";
import { Sparkles } from "lucide-react";
import type { ProseVarietySummary } from "../../types";

export interface ProseVarietyPillProps {
  summary: ProseVarietySummary | null | undefined;
  onClick: () => void;
}

export const ProseVarietyPill: React.FC<ProseVarietyPillProps> = ({
  summary,
  onClick,
}) => {
  if (!summary) return null;

  const autoEnabled = Boolean(summary.auto_mode_enabled);
  const autoCount = summary.active_auto_hints?.length ?? 0;
  const effectiveAutoCount = autoEnabled ? autoCount : 0;
  const status = summary.overall_status;

  if (
    (status === "clean" || status === "insufficient_data") &&
    effectiveAutoCount === 0
  ) {
    return null;
  }

  let variantClass = "prose-variety-pill--alert";
  let labelText =
    summary.finding_count > 0
      ? `${summary.finding_count} ${summary.finding_count === 1 ? "tic" : "tics"}`
      : "Low variety";

  if (effectiveAutoCount > 0) {
    variantClass = "prose-variety-pill--auto-active";
    labelText = `Auto · ${effectiveAutoCount}`;
  }

  const mattrPct = Math.round((summary.lexical_diversity_mattr ?? 0) * 100);
  const autoWatchNote = autoEnabled
    ? ` (Auto · ${summary.auto_sensitivity} watching)`
    : "";
  const tooltip =
    effectiveAutoCount > 0
      ? `Prose Variety Auto Mode active (${effectiveAutoCount} steering hint${
          effectiveAutoCount === 1 ? "" : "s"
        } staged · MATTR ${mattrPct}%). Click to inspect.`
      : summary.finding_count > 0
        ? `Prose Variety: ${
            status === "elevated" ? "Elevated repetition" : "Mild repetition"
          } (${summary.finding_count} findings · MATTR ${mattrPct}%)${autoWatchNote}. Click to inspect.`
        : `Prose Variety: Low lexical variety (MATTR ${mattrPct}%)${autoWatchNote}. Click to inspect.`;

  return (
    <button
      type="button"
      className={`prose-variety-pill ${variantClass}`}
      onClick={onClick}
      title={tooltip}
      aria-label={tooltip}
    >
      <Sparkles size={11} aria-hidden="true" />
      <span className="prose-variety-pill-label">{labelText}</span>
    </button>
  );
};
