import type { ProviderModelInfo, SamplerPresetId } from "../types";
import { UNWINDOWED_LONG_FORM_MAX_TOKENS } from "../utils/samplerPresets";
import type { RelayDriver } from "./types";

export const UNWINDOWED_UNSAFE_PENALTY_KEYS = new Set([
  "frequency_penalty",
  "repeat_penalty",
  "repetition_penalty",
]);

const NAMED_SAMPLER_PRESETS = new Set<string>([
  "balanced",
  "anti_cliche",
  "grounded",
]);

const OLLAMA_KEYS = new Set([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repeat_penalty",
  "repeat_last_n",
]);

const WEBGPU_KEYS = new Set([
  "top_p",
  "frequency_penalty",
  "presence_penalty",
  "repetition_penalty",
]);

const OPENROUTER_CEILING = new Set([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repetition_penalty",
]);

const NANOGPT_KEYS = new Set([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repetition_penalty",
]);

const OPENAI_COMPAT_ALL_KEYS = new Set([
  "top_p",
  "min_p",
  "top_k",
  "frequency_penalty",
  "presence_penalty",
  "repetition_penalty",
  "repeat_last_n",
  "dry_multiplier",
  "dry_base",
  "dry_allowed_length",
  "xtc_probability",
  "xtc_threshold",
]);

export const SAMPLER_FALLBACK_TIERS: readonly (readonly string[])[] = [
  [
    "dry_multiplier",
    "dry_base",
    "dry_allowed_length",
    "xtc_probability",
    "xtc_threshold",
    "repeat_last_n",
  ],
  ["min_p", "top_k", "repetition_penalty"],
  ["frequency_penalty", "presence_penalty", "top_p"],
];

function gateDependentSamplers(
  out: Record<string, number>
): Record<string, number> {
  if (out.dry_multiplier === undefined || out.dry_multiplier <= 0) {
    delete out.dry_base;
    delete out.dry_allowed_length;
  }
  if (out.xtc_probability === undefined || out.xtc_probability <= 0) {
    delete out.xtc_threshold;
  }
  const repVal = out.repetition_penalty ?? out.repeat_penalty;
  if (repVal === undefined || repVal === 1.0) {
    delete out.repeat_last_n;
  }
  return out;
}

function cleanFiniteSamplers(
  raw?: Record<string, number> | null
): Record<string, number> {
  if (!raw || typeof raw !== "object") return {};
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(raw)) {
    if (typeof v === "number" && Number.isFinite(v)) {
      out[k] = v;
    }
  }
  return gateDependentSamplers(out);
}

export function isLongFormSamplerCall(
  maxTokens?: number | null,
  longForm?: boolean
): boolean {
  if (longForm) return true;
  return (
    typeof maxTokens === "number" &&
    Number.isFinite(maxTokens) &&
    maxTokens > UNWINDOWED_LONG_FORM_MAX_TOKENS
  );
}

export function stripUnwindowedPenaltiesFromPayload(
  payload: Record<string, unknown>,
  opts?: { maxTokens?: number | null; longForm?: boolean }
): Record<string, unknown> {
  const rawMax = opts?.maxTokens ?? payload.max_tokens;
  const effMax = typeof rawMax === "number" && Number.isFinite(rawMax) ? rawMax : null;
  if (!isLongFormSamplerCall(effMax, opts?.longForm) || "repeat_last_n" in payload) {
    return { ...payload };
  }
  const out = { ...payload };
  for (const key of UNWINDOWED_UNSAFE_PENALTY_KEYS) {
    delete out[key];
  }
  return out;
}

/** Extract sanitized `supported_parameters` from OpenRouter / AI Horde model payloads. */
export function extractSupportedParameters(item: unknown): string[] | undefined {
  if (!item || typeof item !== "object") return undefined;
  const raw = (item as { supported_parameters?: unknown }).supported_parameters;
  if (!Array.isArray(raw)) return undefined;
  const cleaned = raw
    .filter((p): p is string => typeof p === "string" && p.trim().length > 0)
    .map((p) => p.trim());
  return cleaned.length > 0 ? cleaned : undefined;
}

/** Parse OpenRouter `/api/v1/models` payload including `supported_parameters`. */
export function parseOpenRouterModels(
  payload: any,
  isEmbeddingName: (name: string) => boolean
): ProviderModelInfo[] {
  const raw = Array.isArray(payload?.data) ? payload.data : [];
  return raw
    .filter((item: any) => typeof item?.id === "string" && item.id.trim())
    .map((item: any) => {
      const modelId = String(item.id);
      const modality = String(item?.architecture?.modality || "");
      const isEmbed =
        modality.toLowerCase().includes("embedding") || isEmbeddingName(modelId);
      const ctx = item?.context_length;
      const paramSize =
        typeof ctx === "number" && ctx > 0 ? `${Math.floor(ctx / 1000)}k ctx` : "";
      const family = modelId.includes("/") ? modelId.split("/")[0] : "";
      const rawEfforts = Array.isArray(item?.reasoning?.supported_efforts)
        ? item.reasoning.supported_efforts
            .filter((e: unknown): e is string => typeof e === "string" && e.trim().length > 0)
            .map((e: string) => e.trim().toLowerCase())
        : [];
      return {
        name: modelId,
        size_mb: 0,
        parameter_size: paramSize,
        quantization_level: "",
        family,
        is_embedding: isEmbed,
        supported_parameters: extractSupportedParameters(item),
        reasoning_supported_efforts: rawEfforts,
      };
    });
}

/** Parse AI Horde `/v1/models` payload including `supported_parameters`. */
export function parseAiHordeModels(
  payload: any,
  isEmbeddingName: (name: string) => boolean
): ProviderModelInfo[] {
  const raw = Array.isArray(payload?.data)
    ? payload.data
    : Array.isArray(payload)
      ? payload
      : [];
  const models: ProviderModelInfo[] = [];
  for (const item of raw) {
    const id = typeof item === "string" ? item : String(item?.id || item?.name || "");
    if (!id.trim()) continue;
    const workers = typeof item?.workers === "number" ? item.workers : 0;
    const queued = typeof item?.queued === "number" ? item.queued : 0;
    models.push({
      name: id,
      size_mb: 0,
      parameter_size: workers > 0 ? `${workers} worker${workers === 1 ? "" : "s"}` : "",
      quantization_level: "",
      family: id.includes("/") ? id.split("/")[0] : "",
      is_embedding: isEmbeddingName(id),
      workers,
      queued,
      supported_parameters: extractSupportedParameters(item),
    });
  }
  return models;
}

/** Filter canonical relay samplers for native Ollama `/api/chat` `options`. */
export function filterOllamaSamplers(
  raw?: Record<string, number> | null
): Record<string, number> {
  const clean = cleanFiniteSamplers(raw);
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(clean)) {
    if (OLLAMA_KEYS.has(k)) {
      out[k] = v;
    }
  }
  return out;
}

export interface OpenAiSamplerFilterOptions {
  maxTokens?: number | null;
  longForm?: boolean;
  supportedParameters?: readonly string[] | null;
  samplerPreset?: SamplerPresetId | null;
}

/** Filter & map canonical relay samplers (`repeat_penalty` -> `repetition_penalty`) for WebLLM. */
export function filterWebGpuSamplers(
  raw?: Record<string, number> | null,
  opts?: Pick<OpenAiSamplerFilterOptions, "maxTokens" | "longForm" | "samplerPreset">
): Record<string, number> {
  const clean = cleanFiniteSamplers(raw);
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(clean)) {
    const wireKey = k === "repeat_penalty" ? "repetition_penalty" : k;
    if (WEBGPU_KEYS.has(wireKey)) {
      out[wireKey] = v;
    }
  }
  const isNamedPreset =
    typeof opts?.samplerPreset === "string" &&
    NAMED_SAMPLER_PRESETS.has(opts.samplerPreset);
  if (isNamedPreset || isLongFormSamplerCall(opts?.maxTokens, opts?.longForm)) {
    for (const key of UNWINDOWED_UNSAFE_PENALTY_KEYS) {
      delete out[key];
    }
  }
  return out;
}

/** Filter & map canonical relay samplers for OpenAI-compatible remote endpoints (with Claude & unwindowed guards). */
export function filterOpenAiSamplers(
  raw: Record<string, number> | null | undefined,
  driver: RelayDriver,
  model: string,
  opts?: OpenAiSamplerFilterOptions
): Record<string, number> {
  const clean = cleanFiniteSamplers(raw);
  const isClaude = (model || "").toLowerCase().includes("claude");
  const ceiling =
    driver === "openrouter"
      ? OPENROUTER_CEILING
      : driver === "nanogpt"
        ? NANOGPT_KEYS
        : driver === "webgpu"
          ? WEBGPU_KEYS
          : OPENAI_COMPAT_ALL_KEYS;

  const advertised = opts?.supportedParameters
    ?.filter((p): p is string => typeof p === "string" && p.trim().length > 0)
    .map((p) => p.trim());
  const supportedSet = advertised && advertised.length > 0 ? new Set(advertised) : null;

  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(clean)) {
    const wireKey = k === "repeat_penalty" ? "repetition_penalty" : k;
    if (!ceiling.has(wireKey)) continue;
    if (isClaude && wireKey === "top_p") continue;
    if (supportedSet) {
      if (wireKey === "repetition_penalty") {
        if (!supportedSet.has("repeat_penalty") && !supportedSet.has("repetition_penalty")) {
          continue;
        }
      } else if (!supportedSet.has(wireKey)) {
        continue;
      }
    }
    out[wireKey] = v;
  }
  gateDependentSamplers(out);

  const isAlwaysUnwindowed =
    driver === "openrouter" || driver === "nanogpt" || driver === "webgpu";
  const windowed =
    !isAlwaysUnwindowed && (!supportedSet || supportedSet.has("repeat_last_n"));
  const isNamedPreset =
    typeof opts?.samplerPreset === "string" &&
    NAMED_SAMPLER_PRESETS.has(opts.samplerPreset);
  const isLongForm = isLongFormSamplerCall(opts?.maxTokens, opts?.longForm);

  if (
    (!windowed && (isNamedPreset || isLongForm)) ||
    (isLongForm && !("repeat_last_n" in out))
  ) {
    for (const key of UNWINDOWED_UNSAFE_PENALTY_KEYS) {
      delete out[key];
    }
    gateDependentSamplers(out);
  }
  return out;
}

/** Strip the next highest-risk sampler tier from an OpenAI-compatible payload on HTTP 400/422. */
export function stripNextSamplerTier(
  activePayload: Record<string, unknown>,
  opts?: { maxTokens?: number | null; longForm?: boolean }
): Record<string, unknown> | null {
  for (const tier of SAMPLER_FALLBACK_TIERS) {
    if (tier.some((k) => k in activePayload)) {
      let next: Record<string, unknown> = { ...activePayload };
      for (const k of tier) {
        delete next[k];
      }
      if ("repeat_last_n" in activePayload && !("repeat_last_n" in next)) {
        next = stripUnwindowedPenaltiesFromPayload(next, opts);
      }
      return next;
    }
  }
  return null;
}
