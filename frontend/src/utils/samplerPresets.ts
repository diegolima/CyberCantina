import type {
  ProseSamplerConfig,
  ProviderType,
  SamplerPresetId,
} from "../types";

export type SamplerFieldKey =
  | "top_p"
  | "min_p"
  | "top_k"
  | "frequency_penalty"
  | "presence_penalty"
  | "repeat_penalty"
  | "repeat_last_n"
  | "dry_multiplier"
  | "dry_base"
  | "dry_allowed_length"
  | "xtc_probability"
  | "xtc_threshold";

export type SamplerFieldGroup = "core" | "extended";

export interface SamplerFieldSpec {
  key: SamplerFieldKey;
  label: string;
  shortLabel: string;
  group: SamplerFieldGroup;
  min: number;
  max: number;
  step: number;
  decimals: number;
  integer?: boolean;
  defaultAnchor: number;
  hint: string;
}

export interface SamplerPresetMeta {
  id: SamplerPresetId;
  label: string;
  description: string;
}

export const UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024;

export const SAMPLER_PRESET_ORDER: readonly SamplerPresetId[] = [
  "default",
  "balanced",
  "anti_cliche",
  "grounded",
  "custom",
] as const;

export const SAMPLER_PRESET_META: Record<SamplerPresetId, SamplerPresetMeta> = {
  default: {
    id: "default",
    label: "Default",
    description: "Uses the provider and model defaults with zero extra sampling parameters.",
  },
  balanced: {
    id: "balanced",
    label: "Balanced",
    description: "Subtle anti-repetition and Min-P filtering without flattening character voice.",
  },
  anti_cliche: {
    id: "anti_cliche",
    label: "Anti-Cliché",
    description: "Stronger sequence-repetition breaking (DRY, light XTC, and penalties) for trope-heavy models.",
  },
  grounded: {
    id: "grounded",
    label: "Grounded",
    description: "Tighter tail truncation and mild penalties for crisp, focused dialogue and action.",
  },
  custom: {
    id: "custom",
    label: "Custom",
    description: "Manual Advanced Samplers overrides tailored to your model.",
  },
};

export const SAMPLER_PRESETS: Record<
  SamplerPresetId,
  Partial<Record<SamplerFieldKey, number>>
> = {
  default: {},
  balanced: {
    min_p: 0.05,
    frequency_penalty: 0.1,
    presence_penalty: 0.1,
    repeat_penalty: 1.03,
    repeat_last_n: 128,
    dry_multiplier: 0.5,
    dry_base: 1.75,
    dry_allowed_length: 2,
  },
  anti_cliche: {
    min_p: 0.06,
    frequency_penalty: 0.2,
    presence_penalty: 0.25,
    repeat_penalty: 1.06,
    repeat_last_n: 256,
    dry_multiplier: 0.8,
    dry_base: 1.75,
    dry_allowed_length: 2,
    xtc_probability: 0.1,
    xtc_threshold: 0.15,
  },
  grounded: {
    top_p: 0.85,
    min_p: 0.08,
    frequency_penalty: 0.08,
    presence_penalty: 0.05,
    repeat_penalty: 1.03,
    repeat_last_n: 64,
  },
  custom: {},
};

export const SAMPLER_FIELD_SPECS: readonly SamplerFieldSpec[] = [
  {
    key: "top_p",
    label: "Top-P (Nucleus)",
    shortLabel: "Top-P",
    group: "core",
    min: 0.05,
    max: 1.0,
    step: 0.01,
    decimals: 2,
    defaultAnchor: 0.95,
    hint: "Cumulative probability cutoff; omitted automatically on Claude models when temperature is set.",
  },
  {
    key: "min_p",
    label: "Min-P",
    shortLabel: "Min-P",
    group: "core",
    min: 0.0,
    max: 0.5,
    step: 0.01,
    decimals: 2,
    defaultAnchor: 0.05,
    hint: "Scales the minimum token probability relative to the top token; curbs incoherent tail picks.",
  },
  {
    key: "top_k",
    label: "Top-K",
    shortLabel: "Top-K",
    group: "core",
    min: 0,
    max: 200,
    step: 1,
    decimals: 0,
    integer: true,
    defaultAnchor: 40,
    hint: "Limits each step to the K most likely tokens (0 disables).",
  },
  {
    key: "frequency_penalty",
    label: "Frequency Penalty",
    shortLabel: "Freq",
    group: "core",
    min: -2.0,
    max: 2.0,
    step: 0.05,
    decimals: 2,
    defaultAnchor: 0.1,
    hint: "Penalizes tokens proportionally to how often they already appeared in the reply.",
  },
  {
    key: "presence_penalty",
    label: "Presence Penalty",
    shortLabel: "Pres",
    group: "core",
    min: -2.0,
    max: 2.0,
    step: 0.05,
    decimals: 2,
    defaultAnchor: 0.1,
    hint: "Flat penalty once a token appears at all, encouraging fresh vocabulary.",
  },
  {
    key: "repeat_penalty",
    label: "Repeat Penalty",
    shortLabel: "Rep",
    group: "core",
    min: 0.8,
    max: 2.0,
    step: 0.01,
    decimals: 2,
    defaultAnchor: 1.03,
    hint: "Multiplicative repetition penalty (1.0 is neutral; mapped to repetition_penalty on OpenAI-compat).",
  },
  {
    key: "repeat_last_n",
    label: "Repeat Window (last N)",
    shortLabel: "Rep N",
    group: "core",
    min: 0,
    max: 2048,
    step: 16,
    decimals: 0,
    integer: true,
    defaultAnchor: 128,
    hint: "Lookback window in tokens for repeat_penalty (applied only when Repeat Penalty != 1.0).",
  },
  {
    key: "dry_multiplier",
    label: "DRY Multiplier",
    shortLabel: "DRY",
    group: "extended",
    min: 0.0,
    max: 5.0,
    step: 0.05,
    decimals: 2,
    defaultAnchor: 0.5,
    hint: "Don't Repeat Yourself penalty breaking n-gram phrase loops (llama.cpp / vLLM / KoboldCpp / AI Horde).",
  },
  {
    key: "dry_base",
    label: "DRY Base",
    shortLabel: "DRY Base",
    group: "extended",
    min: 1.0,
    max: 4.0,
    step: 0.05,
    decimals: 2,
    defaultAnchor: 1.75,
    hint: "Exponential growth base for longer repeated sequences (sent only when DRY Multiplier > 0).",
  },
  {
    key: "dry_allowed_length",
    label: "DRY Allowed Length",
    shortLabel: "DRY Len",
    group: "extended",
    min: 1,
    max: 20,
    step: 1,
    decimals: 0,
    integer: true,
    defaultAnchor: 2,
    hint: "Minimum n-gram length in tokens before DRY triggers (sent only when DRY Multiplier > 0).",
  },
  {
    key: "xtc_probability",
    label: "XTC Probability",
    shortLabel: "XTC",
    group: "extended",
    min: 0.0,
    max: 1.0,
    step: 0.05,
    decimals: 2,
    defaultAnchor: 0.1,
    hint: "Exclude Top Choices: occasionally drops overly predictable clichés to surface natural alternatives.",
  },
  {
    key: "xtc_threshold",
    label: "XTC Threshold",
    shortLabel: "XTC Thr",
    group: "extended",
    min: 0.0,
    max: 0.5,
    step: 0.01,
    decimals: 2,
    defaultAnchor: 0.15,
    hint: "Minimum probability a token needs before XTC considers excluding it (sent when XTC Probability > 0).",
  },
] as const;

export const SAMPLER_FIELD_KEYS: readonly SamplerFieldKey[] =
  SAMPLER_FIELD_SPECS.map((s) => s.key);

const OLLAMA_SUPPORTED = new Set<SamplerFieldKey>([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repeat_penalty",
  "repeat_last_n",
]);

const WEBGPU_SUPPORTED = new Set<SamplerFieldKey>([
  "top_p",
  "frequency_penalty",
  "presence_penalty",
  "repeat_penalty",
]);

const OPENROUTER_CEILING = new Set<SamplerFieldKey>([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repeat_penalty",
]);

const NANOGPT_SUPPORTED = new Set<SamplerFieldKey>([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repeat_penalty",
]);

const ALL_SUPPORTED = new Set<SamplerFieldKey>(SAMPLER_FIELD_KEYS);

/** Canonicalize samplers: null / default / empty custom -> null; named presets -> canonical copy. */
export function canonicalizeSamplers(
  cfg?: ProseSamplerConfig | null
): ProseSamplerConfig | null {
  if (!cfg) return null;
  const preset: SamplerPresetId =
    cfg.preset && cfg.preset in SAMPLER_PRESETS ? cfg.preset : "default";
  if (preset === "default") return null;
  if (preset === "balanced" || preset === "anti_cliche" || preset === "grounded") {
    return { preset, ...SAMPLER_PRESETS[preset] };
  }
  const customOut: ProseSamplerConfig = { preset: "custom" };
  let hasAny = false;
  for (const spec of SAMPLER_FIELD_SPECS) {
    const val = cfg[spec.key];
    if (typeof val === "number" && Number.isFinite(val)) {
      customOut[spec.key] = val;
      hasAny = true;
    }
  }
  return hasAny ? customOut : null;
}

/** Clone a ProseSamplerConfig safely (returns null for default/empty). */
export function cloneSamplers(
  cfg?: ProseSamplerConfig | null
): ProseSamplerConfig | null {
  const canon = canonicalizeSamplers(cfg);
  return canon ? { ...canon } : null;
}

/** Check deep equality between two sampler configs after canonicalization. */
export function samplersEqual(
  a?: ProseSamplerConfig | null,
  b?: ProseSamplerConfig | null
): boolean {
  const ca = canonicalizeSamplers(a);
  const cb = canonicalizeSamplers(b);
  if (ca === null && cb === null) return true;
  if (ca === null || cb === null) return false;
  if (ca.preset !== cb.preset) return false;
  for (const key of SAMPLER_FIELD_KEYS) {
    if ((ca[key] ?? null) !== (cb[key] ?? null)) return false;
  }
  return true;
}

/** Resolve active numeric values (with dependent-parameter gating) for display or summary. */
export function resolveSamplerValues(
  cfg?: ProseSamplerConfig | null
): Partial<Record<SamplerFieldKey, number>> {
  const canon = canonicalizeSamplers(cfg);
  if (!canon) return {};
  const out: Partial<Record<SamplerFieldKey, number>> = {};
  for (const key of SAMPLER_FIELD_KEYS) {
    const val = canon[key];
    if (typeof val === "number" && Number.isFinite(val)) {
      out[key] = val;
    }
  }
  if (out.dry_multiplier === undefined || out.dry_multiplier <= 0) {
    delete out.dry_base;
    delete out.dry_allowed_length;
  }
  if (out.xtc_probability === undefined || out.xtc_probability <= 0) {
    delete out.xtc_threshold;
  }
  if (out.repeat_penalty === undefined || out.repeat_penalty === 1.0) {
    delete out.repeat_last_n;
  }
  return out;
}

export function getSamplerPresetLabel(cfg?: ProseSamplerConfig | null): string {
  const canon = canonicalizeSamplers(cfg);
  return SAMPLER_PRESET_META[canon?.preset ?? "default"].label;
}

export function formatSamplersSummary(cfg?: ProseSamplerConfig | null): string {
  const canon = canonicalizeSamplers(cfg);
  if (!canon) return "Default (Provider)";
  const vals = resolveSamplerValues(canon);
  const parts: string[] = [];
  if (vals.min_p !== undefined) parts.push(`Min-P ${vals.min_p.toFixed(2)}`);
  if (vals.top_p !== undefined) parts.push(`Top-P ${vals.top_p.toFixed(2)}`);
  if (vals.frequency_penalty !== undefined)
    parts.push(`Freq ${vals.frequency_penalty.toFixed(2)}`);
  if (vals.presence_penalty !== undefined)
    parts.push(`Pres ${vals.presence_penalty.toFixed(2)}`);
  if (vals.repeat_penalty !== undefined)
    parts.push(`Rep ${vals.repeat_penalty.toFixed(2)}`);
  if (vals.dry_multiplier !== undefined && vals.dry_multiplier > 0)
    parts.push(`DRY ${vals.dry_multiplier.toFixed(2)}`);
  if (vals.xtc_probability !== undefined && vals.xtc_probability > 0)
    parts.push(`XTC ${vals.xtc_probability.toFixed(2)}`);
  return parts.slice(0, 4).join(" · ") || SAMPLER_PRESET_META[canon.preset].label;
}

export interface SamplerCapabilities {
  supported: Set<SamplerFieldKey>;
  claudeTopPBlocked: boolean;
  providerLabel: string;
}

/** Compute supported sampler keys for a provider/model combination. */
export function getSamplerCapabilities(opts: {
  providerType?: ProviderType | null;
  model?: string;
  protocol?: "ollama_native" | "openai_compat" | null;
  supportedParameters?: readonly string[] | null;
}): SamplerCapabilities {
  const ptype = opts.providerType ?? "ollama";
  const model = (opts.model ?? "").toLowerCase();
  const isOllamaNative =
    (ptype === "ollama" || ptype === "browser_ollama") &&
    opts.protocol !== "openai_compat";
  const isClaude = model.includes("claude");

  let base: Set<SamplerFieldKey>;
  let providerLabel = "OpenAI-Compatible";
  if (isOllamaNative) {
    base = new Set(OLLAMA_SUPPORTED);
    providerLabel = "Ollama";
  } else if (ptype === "webgpu") {
    base = new Set(WEBGPU_SUPPORTED);
    providerLabel = "WebGPU";
  } else if (ptype === "openrouter") {
    base = new Set(OPENROUTER_CEILING);
    providerLabel = "OpenRouter";
  } else if (ptype === "nanogpt") {
    base = new Set(NANOGPT_SUPPORTED);
    providerLabel = "NanoGPT";
  } else if (ptype === "aihorde") {
    base = new Set(ALL_SUPPORTED);
    providerLabel = "AI Horde";
  } else {
    base = new Set(ALL_SUPPORTED);
  }

  let claudeTopPBlocked = false;
  if (!isOllamaNative && isClaude && base.has("top_p")) {
    base.delete("top_p");
    claudeTopPBlocked = true;
  }

  const advertised = opts.supportedParameters?.filter((p) => p && p.trim());
  if (advertised && advertised.length > 0 && !isOllamaNative) {
    const advSet = new Set(advertised.map((p) => p.trim()));
    for (const key of Array.from(base)) {
      if (key === "repeat_penalty") {
        if (!advSet.has("repeat_penalty") && !advSet.has("repetition_penalty")) {
          base.delete(key);
        }
      } else if (!advSet.has(key)) {
        base.delete(key);
      }
    }
  }

  return { supported: base, claudeTopPBlocked, providerLabel };
}

/** Return active sampler field labels that the selected provider/model will skip. */
export function getUnsupportedActiveSamplers(
  cfg: ProseSamplerConfig | null | undefined,
  caps: SamplerCapabilities
): SamplerFieldSpec[] {
  const active = resolveSamplerValues(cfg);
  return SAMPLER_FIELD_SPECS.filter(
    (spec) => active[spec.key] !== undefined && !caps.supported.has(spec.key)
  );
}

export type UnwindowedBypassReason = "unwindowed_preset" | "unwindowed_long_form";

export interface UnwindowedBypassInfo {
  specs: SamplerFieldSpec[];
  reason: UnwindowedBypassReason | null;
  providerLabel: string;
}

const UNWINDOWED_GUARDED_KEYS: readonly SamplerFieldKey[] = [
  "frequency_penalty",
  "repeat_penalty",
];

/** Return active penalty fields that the unwindowed cloud/long-form guard will auto-bypass on the wire. */
export function getUnwindowedBypassedSamplers(
  cfg: ProseSamplerConfig | null | undefined,
  opts: {
    providerType?: ProviderType | null;
    model?: string;
    protocol?: "ollama_native" | "openai_compat" | null;
    supportedParameters?: readonly string[] | null;
    maxTokens?: number | null;
    roleHint?: "actor" | "chapter";
  }
): UnwindowedBypassInfo {
  const canon = canonicalizeSamplers(cfg);
  const caps = getSamplerCapabilities(opts);
  if (!canon) {
    return { specs: [], reason: null, providerLabel: caps.providerLabel };
  }

  const ptype = opts.providerType ?? "ollama";
  const isOllamaNative =
    (ptype === "ollama" || ptype === "browser_ollama") &&
    opts.protocol !== "openai_compat";
  if (isOllamaNative) {
    return { specs: [], reason: null, providerLabel: caps.providerLabel };
  }

  const active = resolveSamplerValues(canon);
  const guardedSpecs = SAMPLER_FIELD_SPECS.filter(
    (spec) =>
      UNWINDOWED_GUARDED_KEYS.includes(spec.key) &&
      active[spec.key] !== undefined &&
      caps.supported.has(spec.key)
  );
  if (guardedSpecs.length === 0) {
    return { specs: [], reason: null, providerLabel: caps.providerLabel };
  }

  const isAlwaysUnwindowed =
    ptype === "openrouter" || ptype === "nanogpt" || ptype === "webgpu";
  const hasAdvertisedParams = Boolean(
    opts.supportedParameters?.some((p) => Boolean(p && p.trim()))
  );
  const isUnwindowedProvider =
    isAlwaysUnwindowed ||
    (hasAdvertisedParams && !caps.supported.has("repeat_last_n"));

  const isNamedPreset =
    canon.preset === "balanced" ||
    canon.preset === "anti_cliche" ||
    canon.preset === "grounded";
  if (isNamedPreset && isUnwindowedProvider) {
    return {
      specs: guardedSpecs,
      reason: "unwindowed_preset",
      providerLabel: caps.providerLabel,
    };
  }

  const isLongForm =
    opts.roleHint === "chapter" ||
    (typeof opts.maxTokens === "number" &&
      Number.isFinite(opts.maxTokens) &&
      opts.maxTokens > UNWINDOWED_LONG_FORM_MAX_TOKENS);
  if (isLongForm && (isUnwindowedProvider || active.repeat_last_n === undefined)) {
    return {
      specs: guardedSpecs,
      reason: "unwindowed_long_form",
      providerLabel: caps.providerLabel,
    };
  }

  return { specs: [], reason: null, providerLabel: caps.providerLabel };
}
