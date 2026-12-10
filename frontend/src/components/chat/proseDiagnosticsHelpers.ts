import type {
  ProseAutoSensitivity,
  ProseDiagnosticSeverity,
  ProseDiagnosticsStatus,
  ProseFindingImpactItem,
  ProseImpactStatus,
  ProseImpactVerdict,
  ProseTurnTrendPoint,
  ProviderType,
} from "../../types";
import { appendNarratorGuidanceHint } from "../../utils/mentions";
import { getSamplerCapabilities } from "../../utils/samplerPresets";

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

export type TurnPresenceState =
  | "hit"
  | "hit_guided"
  | "clean_guided"
  | "clean";

export interface ProseTurnPresenceCell {
  depth: number;
  state: TurnPresenceState;
}

export function buildTurnPresenceCells(
  windowTurnDepths: readonly number[],
  hitTurnDepths: readonly number[],
  turnTrend: readonly ProseTurnTrendPoint[] | undefined,
  hintId: string
): ProseTurnPresenceCell[] {
  const hitSet = new Set(hitTurnDepths);
  const guidedSet = new Set<number>();
  for (const pt of turnTrend ?? []) {
    if (pt.applied_hint_ids.includes(hintId)) {
      guidedSet.add(pt.depth_index);
    }
  }
  const depths =
    windowTurnDepths.length > 0
      ? windowTurnDepths
      : hitTurnDepths;
  return depths.map((depth) => {
    const isHit = hitSet.has(depth);
    const isGuided = guidedSet.has(depth);
    if (isHit && isGuided) return { depth, state: "hit_guided" };
    if (isHit) return { depth, state: "hit" };
    if (isGuided) return { depth, state: "clean_guided" };
    return { depth, state: "clean" };
  });
}

export function getImpactVerdictMeta(verdict: ProseImpactVerdict): {
  label: string;
  className: string;
} {
  switch (verdict) {
    case "effective":
      return { label: "Effective", className: "is-effective" };
    case "improving":
      return { label: "Improving", className: "is-improving" };
    case "low_effect":
      return { label: "Low Effect", className: "is-low-effect" };
    case "evaluating":
    default:
      return { label: "Evaluating…", className: "is-evaluating" };
  }
}

export function getImpactStatusLabel(
  status: ProseImpactStatus,
  cooldownRemaining: number
): string {
  switch (status) {
    case "cooldown":
      return cooldownRemaining > 0
        ? `Cooldown (${cooldownRemaining}t)`
        : "Cooldown";
    case "snoozed":
      return "Snoozed";
    case "resolved":
      return "Resolved";
    case "active":
    default:
      return "Active";
  }
}

export function formatBeforeAfterRate(item: ProseFindingImpactItem): string {
  const beforeStr =
    item.before_turns > 0
      ? `${item.before_hits}/${item.before_turns} before`
      : "No baseline";
  const afterStr =
    item.after_turns > 0
      ? `${item.after_hits}/${item.after_turns} after`
      : "0 turns after";
  return `${beforeStr} → ${afterStr}`;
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

export interface ActorSamplerContext {
  providerType?: ProviderType | null;
  model?: string;
  protocol?: "ollama_native" | "openai_compat" | null;
  supportedParameters?: readonly string[] | null;
}

export type ActorSamplerCtaAction =
  | { kind: "open_settings"; label: string }
  | { kind: "enable_auto"; label: string }
  | { kind: "upgrade_sensitivity"; label: string }
  | { kind: "unsupported_note"; label: string; settingsActionLabel?: string };

/** Resolve capability-aware Impact Panel action for low-effect guidance rows. */
export function resolveActorSamplerCta(opts: {
  actorContext?: ActorSamplerContext | null;
  autoModeEnabled: boolean;
  autoSensitivity: ProseAutoSensitivity;
  hasOnOpenSettings: boolean;
  hasOnEnableAutoMode: boolean;
  hasOnUpgradeSensitivity: boolean;
}): ActorSamplerCtaAction | null {
  const {
    actorContext,
    autoModeEnabled,
    autoSensitivity,
    hasOnOpenSettings,
    hasOnEnableAutoMode,
    hasOnUpgradeSensitivity,
  } = opts;
  if (
    !actorContext ||
    (!actorContext.providerType && !actorContext.model?.trim())
  ) {
    return hasOnOpenSettings
      ? { kind: "open_settings", label: "Actor Samplers" }
      : null;
  }

  const caps = getSamplerCapabilities({
    providerType: actorContext.providerType ?? null,
    model: actorContext.model ?? "",
    protocol: actorContext.protocol ?? null,
    supportedParameters: actorContext.supportedParameters ?? null,
  });

  const hasAdvertisedParams = Boolean(
    actorContext.supportedParameters &&
      actorContext.supportedParameters.length > 0
  );
  const isUnprobedClaude = caps.claudeTopPBlocked && !hasAdvertisedParams;

  const hasDryXtc =
    !isUnprobedClaude &&
    (caps.supported.has("dry_multiplier") ||
      caps.supported.has("xtc_probability"));
  if (hasDryXtc) {
    return hasOnOpenSettings
      ? { kind: "open_settings", label: "Try Actor Samplers (DRY/XTC)" }
      : null;
  }

  const hasPenalties =
    !isUnprobedClaude &&
    (caps.supported.has("frequency_penalty") ||
      caps.supported.has("presence_penalty") ||
      caps.supported.has("repeat_penalty"));
  if (hasPenalties) {
    return hasOnOpenSettings
      ? { kind: "open_settings", label: "Tune Actor Samplers" }
      : null;
  }

  if (!autoModeEnabled && hasOnEnableAutoMode) {
    return { kind: "enable_auto", label: "Enable Auto Mode" };
  }
  if (
    autoModeEnabled &&
    autoSensitivity !== "strict" &&
    hasOnUpgradeSensitivity
  ) {
    return { kind: "upgrade_sensitivity", label: "Try Strict Auto Mode" };
  }
  return {
    kind: "unsupported_note",
    label:
      "Active model ignores repetition samplers — adjust temperature or prompt",
    settingsActionLabel: hasOnOpenSettings ? "Model Settings" : undefined,
  };
}
