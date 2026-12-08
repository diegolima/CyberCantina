import type {
  ProseDiagnosticSeverity,
  ProseDiagnosticsStatus,
} from "../../types";
import { appendNarratorGuidanceHint } from "../../utils/mentions";

export const PROSE_DIAGNOSTICS_WINDOWS = [10, 20, 35] as const;

export type ProseDiagnosticsWindowOption =
  (typeof PROSE_DIAGNOSTICS_WINDOWS)[number];

export interface ProseStatusMeta {
  label: string;
  className: string;
}

export function getProseStatusMeta(
  status: ProseDiagnosticsStatus
): ProseStatusMeta {
  switch (status) {
    case "clean":
      return { label: "Clean", className: "is-clean" };
    case "mild":
      return { label: "Mild Repetition", className: "is-mild" };
    case "elevated":
      return { label: "Elevated Repetition", className: "is-elevated" };
    case "insufficient_data":
    default:
      return { label: "Need 3+ Generated Turns", className: "" };
  }
}

export function getSeverityBadgeLabel(sev: ProseDiagnosticSeverity): string {
  switch (sev) {
    case "high":
      return "High";
    case "medium":
      return "Medium";
    case "low":
    default:
      return "Low";
  }
}

export function getSeverityBadgeClass(sev: ProseDiagnosticSeverity): string {
  if (sev === "high") return "is-high";
  if (sev === "medium") return "is-medium";
  return "";
}

export function formatTurnDepthSummary(depths: readonly number[]): string {
  if (!depths || depths.length === 0) return "";
  const shown = depths.slice(-6).map((d) => `#${d}`);
  const prefix = depths.length > 6 ? "…" : "";
  return `Turns ${prefix}${shown.join(", ")}`;
}

export function applyTopNarratorHints(
  rawText: string,
  hints: readonly string[],
  maxBatch = 3
): {
  nextText: string;
  addedCount: number;
  duplicateCount: number;
  limitReached: boolean;
} {
  let cursorText = rawText;
  let addedCount = 0;
  let duplicateCount = 0;
  let limitReached = false;

  for (const hint of hints.slice(0, maxBatch)) {
    const res = appendNarratorGuidanceHint(cursorText, hint);
    cursorText = res.nextText;
    if (res.status === "added") {
      addedCount += 1;
    } else if (res.status === "duplicate") {
      duplicateCount += 1;
    } else if (res.status === "limit_reached") {
      limitReached = true;
      break;
    }
  }

  return { nextText: cursorText, addedCount, duplicateCount, limitReached };
}
