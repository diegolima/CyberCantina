import type { ExplicitReasoningEffort, ReasoningEffort } from "../types";

export interface ReasoningEffortOptionMeta {
  value: ReasoningEffort;
  shortLabel: string;
  label: string;
  description: string;
}

export const REASONING_EFFORT_OPTIONS: readonly ReasoningEffortOptionMeta[] = [
  {
    value: "auto",
    shortLabel: "Auto",
    label: "Auto",
    description:
      "Smart-fast default: suppresses thinking on Prose, Phase 1, Chapters & GM on cloud APIs (and all Ollama calls), while allowing provider default thinking on Phase 3 Cognition & Phase 5 Clerk.",
  },
  {
    value: "off",
    shortLabel: "Off",
    label: "Off",
    description:
      "Suppresses internal chain-of-thought across all calls for this role (fastest & lowest token cost).",
  },
  {
    value: "minimal",
    shortLabel: "Min",
    label: "Minimal",
    description: "Forces minimal reasoning effort where supported (maps to Low on Ollama).",
  },
  {
    value: "low",
    shortLabel: "Low",
    label: "Low",
    description: "Forces light reasoning effort across calls for this role.",
  },
  {
    value: "medium",
    shortLabel: "Med",
    label: "Medium",
    description: "Forces moderate reasoning effort across calls for this role.",
  },
  {
    value: "high",
    shortLabel: "High",
    label: "High",
    description: "Forces deep reasoning effort across calls for this role (highest latency & token use).",
  },
];

const EXPLICIT_ORDER: readonly string[] = ["minimal", "low", "medium", "high", "xhigh"];

export const VALID_REASONING_EFFORTS: ReadonlySet<string> = new Set(
  REASONING_EFFORT_OPTIONS.map((o) => o.value)
);

/** Normalize an untyped or optional reasoning effort value to a valid ReasoningEffort. */
export function normalizeReasoningEffort(raw: unknown): ReasoningEffort {
  if (typeof raw === "string") {
    const cleaned = raw.trim().toLowerCase();
    if (VALID_REASONING_EFFORTS.has(cleaned)) {
      return cleaned as ReasoningEffort;
    }
  }
  return "auto";
}

/** Return the human-readable label for a ReasoningEffort value. */
export function getReasoningEffortLabel(value: ReasoningEffort | undefined | null): string {
  const norm = normalizeReasoningEffort(value);
  return REASONING_EFFORT_OPTIONS.find((o) => o.value === norm)?.label ?? "Auto";
}

/** Clamp an explicit reasoning effort to the nearest supported tier (ties favor lower effort). */
export function clampEffortToSupported(
  effort: Exclude<ExplicitReasoningEffort, "off">,
  supportedEfforts?: readonly string[] | null
): string {
  const supported = new Set(
    (supportedEfforts ?? [])
      .map((e) => String(e).trim().toLowerCase())
      .filter((e) => EXPLICIT_ORDER.includes(e))
  );
  if (supported.size === 0 || supported.has(effort)) {
    return effort;
  }
  const targetIdx = EXPLICIT_ORDER.indexOf(effort);
  let bestTier: string = effort;
  let bestDist = EXPLICIT_ORDER.length + 1;
  let bestIdx = targetIdx;
  for (let idx = 0; idx < EXPLICIT_ORDER.length; idx += 1) {
    const candidate = EXPLICIT_ORDER[idx];
    if (!supported.has(candidate)) continue;
    const dist = Math.abs(idx - targetIdx);
    if (dist < bestDist || (dist === bestDist && idx < bestIdx)) {
      bestDist = dist;
      bestIdx = idx;
      bestTier = candidate;
    }
  }
  return bestTier;
}

export interface ReasoningTierSupport {
  supported: boolean;
  mappedTo: string | null;
}

/** Determine whether a reasoning tier is selectable on a model with optional `supportedEfforts`. */
export function getReasoningTierSupport(
  effort: ReasoningEffort,
  supportedEfforts?: readonly string[] | null
): ReasoningTierSupport {
  if (effort === "auto" || effort === "off") {
    return { supported: true, mappedTo: null };
  }
  const normalized = (supportedEfforts ?? [])
    .map((e) => String(e).trim().toLowerCase())
    .filter((e) => EXPLICIT_ORDER.includes(e));
  if (normalized.length === 0) {
    return { supported: true, mappedTo: null };
  }
  if (normalized.includes(effort)) {
    return { supported: true, mappedTo: null };
  }
  return {
    supported: false,
    mappedTo: clampEffortToSupported(effort, normalized),
  };
}

/** Return true when explicit reasoning is enabled on a prose role with a low max_tokens cap. */
export function shouldShowLowMaxTokensReasoningHint(
  effort: ReasoningEffort | undefined | null,
  maxTokens: number | undefined | null
): boolean {
  const norm = normalizeReasoningEffort(effort);
  if (norm === "auto" || norm === "off") return false;
  if (typeof maxTokens !== "number" || !Number.isFinite(maxTokens)) return false;
  return maxTokens < 1536;
}
