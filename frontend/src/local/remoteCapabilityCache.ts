import type { ExplicitReasoningEffort } from "../types";
import {
  SAMPLER_FALLBACK_TIERS,
  UNWINDOWED_UNSAFE_PENALTY_KEYS,
  isLongFormSamplerCall,
  stripUnwindowedPenaltiesFromPayload,
} from "./samplerFilter";

export type ReasoningDowngradeMode = "minimal" | "low" | "exclude" | "omit";

export interface RemoteCapabilityHint {
  strippedSamplerTiers: number;
  reasoningMode: ReasoningDowngradeMode | null;
  reasoningParamUnsupported?: boolean;
  expiresAt: number;
}

export const CAPABILITY_CACHE_MAX_ENTRIES = 256;
export const CAPABILITY_CACHE_TTL_MS = 30 * 60 * 1000;

const REASONING_RANK: Record<string, number> = {
  none: 0,
  minimal: 1,
  low: 2,
  exclude: 3,
  omit: 4,
};

const NON_SAMPLER_BAD_REQUEST_MARKERS: readonly string[] = [
  // Context / token limits
  "context_length_exceeded",
  "context length exceeded",
  "maximum context length",
  "context window",
  "too many tokens",
  "token limit",
  // Quota / billing
  "insufficient_quota",
  "exceeded your current quota",
  "billing",
  "credit balance",
  "payment required",
  // Auth / key
  "invalid_api_key",
  "invalid api key",
  "incorrect api key",
  // Missing model (never match bare "does not exist" to avoid aborting sampler-parameter 400s)
  "model_not_found",
  "model not found",
  "no such model",
];

/** Return true when HTTP 400/422 error text represents a fatal non-sampler failure. */
export function isNonSamplerBadRequestError(errTextLower: string): boolean {
  if (!errTextLower) return false;
  if (NON_SAMPLER_BAD_REQUEST_MARKERS.some((marker) => errTextLower.includes(marker))) {
    return true;
  }
  return errTextLower.includes("model") && errTextLower.includes("does not exist");
}

function classifyReasoningMode(payload: Record<string, unknown>): string {
  if (!("reasoning" in payload)) return "omit";
  const cfg = payload.reasoning;
  if (cfg && typeof cfg === "object") {
    const rec = cfg as Record<string, unknown>;
    const effort = typeof rec.effort === "string" ? rec.effort.trim().toLowerCase() : "";
    if (effort === "none" || effort === "minimal" || effort === "low") {
      return effort;
    }
    if (rec.exclude) {
      return "exclude";
    }
  }
  return "none";
}

function applyReasoningMode(payload: Record<string, unknown>, mode: ReasoningDowngradeMode): void {
  if (mode === "minimal") {
    payload.reasoning = { effort: "minimal", exclude: true };
  } else if (mode === "low") {
    payload.reasoning = { effort: "low", exclude: true };
  } else if (mode === "exclude") {
    payload.reasoning = { exclude: true };
  } else if (mode === "omit") {
    delete payload.reasoning;
  }
}

interface StoredCapabilityRecord {
  providerScope: string;
  rootUrl: string;
  hint: RemoteCapabilityHint;
}

export interface CapabilityKeyParams {
  providerScope: string;
  rootUrl: string;
  model: string;
}

export interface RemoteCapabilityCache {
  get: (params: CapabilityKeyParams) => RemoteCapabilityHint | null;
  applyToPayload: (
    payload: Record<string, unknown>,
    params: CapabilityKeyParams & {
      disableReasoning: boolean;
      reasoningEffort?: ExplicitReasoningEffort | null;
      longForm?: boolean;
    }
  ) => Record<string, unknown>;
  recordDowngrade: (
    params: CapabilityKeyParams & {
      initialPayload: Record<string, unknown>;
      finalPayload: Record<string, unknown>;
      disableReasoning: boolean;
      reasoningEffort?: ExplicitReasoningEffort | null;
      longForm?: boolean;
    }
  ) => void;
  invalidate: (opts?: { providerScope?: string | null; rootUrl?: string | null }) => void;
  clear: () => void;
  size: () => number;
}

function normalizeScope(value: string): string {
  return value.trim().toLowerCase();
}

function normalizeRoot(value: string): string {
  const trimmed = value.trim();
  let end = trimmed.length;
  while (end > 0 && trimmed.charCodeAt(end - 1) === 47) {
    end -= 1;
  }
  return trimmed.slice(0, end).toLowerCase();
}

function normalizeModel(value: string): string {
  return value.trim().toLowerCase();
}

export function createRemoteCapabilityCache(opts?: {
  maxEntries?: number;
  ttlMs?: number;
  now?: () => number;
}): RemoteCapabilityCache {
  const maxEntries = Math.max(1, Math.floor(opts?.maxEntries ?? CAPABILITY_CACHE_MAX_ENTRIES));
  const ttlMs = Math.max(0, opts?.ttlMs ?? CAPABILITY_CACHE_TTL_MS);
  const clock = opts?.now ?? (() => Date.now());
  const entries = new Map<string, StoredCapabilityRecord>();

  const makeKey = (params: CapabilityKeyParams) => ({
    key: `${normalizeScope(params.providerScope)}\0${normalizeRoot(params.rootUrl)}\0${normalizeModel(params.model)}`,
    providerScope: normalizeScope(params.providerScope),
    rootUrl: normalizeRoot(params.rootUrl),
  });

  const get = (params: CapabilityKeyParams): RemoteCapabilityHint | null => {
    const { key } = makeKey(params);
    const rec = entries.get(key);
    if (!rec) return null;
    if (clock() >= rec.hint.expiresAt) {
      entries.delete(key);
      return null;
    }
    entries.delete(key);
    entries.set(key, rec);
    return rec.hint;
  };

  const applyToPayload = (
    payload: Record<string, unknown>,
    params: CapabilityKeyParams & {
      disableReasoning: boolean;
      reasoningEffort?: ExplicitReasoningEffort | null;
      longForm?: boolean;
    }
  ): Record<string, unknown> => {
    const hint = get(params);
    if (!hint) return { ...payload };

    let out: Record<string, unknown> = { ...payload };
    if (hint.strippedSamplerTiers > 0) {
      for (const tierKeys of SAMPLER_FALLBACK_TIERS.slice(0, hint.strippedSamplerTiers)) {
        for (const key of tierKeys) {
          delete out[key];
        }
      }
      out = stripUnwindowedPenaltiesFromPayload(out, { longForm: params.longForm });
    }

    const effectiveEffort: ExplicitReasoningEffort | null =
      params.reasoningEffort !== undefined
        ? params.reasoningEffort
        : params.disableReasoning
          ? "off"
          : null;
    if (hint.reasoningParamUnsupported) {
      delete out.reasoning;
      delete out.reasoning_effort;
    } else if (effectiveEffort === "off") {
      if ("reasoning" in out && hint.reasoningMode !== null) {
        const currentRank = REASONING_RANK[classifyReasoningMode(out)] ?? 0;
        const cachedRank = REASONING_RANK[hint.reasoningMode] ?? 0;
        if (cachedRank > currentRank) {
          applyReasoningMode(out, hint.reasoningMode);
        }
      } else if (hint.reasoningMode === "omit") {
        delete out.reasoning_effort;
      }
    }
    return out;
  };

  const recordDowngrade = (
    params: CapabilityKeyParams & {
      initialPayload: Record<string, unknown>;
      finalPayload: Record<string, unknown>;
      disableReasoning: boolean;
      reasoningEffort?: ExplicitReasoningEffort | null;
      longForm?: boolean;
    }
  ): void => {
    const rawMax = params.initialPayload.max_tokens;
    const initMax =
      typeof rawMax === "number" && Number.isFinite(rawMax) ? rawMax : null;
    const cascadeDroppedUnwindowed =
      isLongFormSamplerCall(initMax, params.longForm) &&
      "repeat_last_n" in params.initialPayload &&
      !("repeat_last_n" in params.finalPayload);

    let strippedTiers = 0;
    for (let idx = 0; idx < SAMPLER_FALLBACK_TIERS.length; idx += 1) {
      const tierKeys = SAMPLER_FALLBACK_TIERS[idx];
      const effectiveKeys =
        cascadeDroppedUnwindowed && idx > 0
          ? tierKeys.filter((k) => !UNWINDOWED_UNSAFE_PENALTY_KEYS.has(k))
          : tierKeys;
      if (effectiveKeys.some((k) => k in params.initialPayload && !(k in params.finalPayload))) {
        strippedTiers = idx + 1;
      }
    }

    const effectiveEffort: ExplicitReasoningEffort | null =
      params.reasoningEffort !== undefined
        ? params.reasoningEffort
        : params.disableReasoning
          ? "off"
          : null;
    const omittedReasoningParam =
      ("reasoning" in params.initialPayload && !("reasoning" in params.finalPayload)) ||
      ("reasoning_effort" in params.initialPayload && !("reasoning_effort" in params.finalPayload));
    const newParamUnsupported = omittedReasoningParam && effectiveEffort !== "off";

    let newReasoningMode: ReasoningDowngradeMode | null = null;
    if (effectiveEffort === "off") {
      if ("reasoning" in params.initialPayload) {
        const initMode = classifyReasoningMode(params.initialPayload);
        const finalMode = classifyReasoningMode(params.finalPayload);
        if (
          (REASONING_RANK[finalMode] ?? 0) > (REASONING_RANK[initMode] ?? 0) &&
          (finalMode === "minimal" ||
            finalMode === "low" ||
            finalMode === "exclude" ||
            finalMode === "omit")
        ) {
          newReasoningMode = finalMode;
        }
      } else if ("reasoning_effort" in params.initialPayload && !("reasoning_effort" in params.finalPayload)) {
        newReasoningMode = "omit";
      }
    }

    if (strippedTiers === 0 && newReasoningMode === null && !newParamUnsupported) {
      return;
    }

    const existing = get(params);
    const mergedTiers = Math.max(existing?.strippedSamplerTiers ?? 0, strippedTiers);
    let mergedReasoning = existing?.reasoningMode ?? null;
    if (newReasoningMode !== null) {
      if (
        mergedReasoning === null ||
        REASONING_RANK[newReasoningMode] > REASONING_RANK[mergedReasoning]
      ) {
        mergedReasoning = newReasoningMode;
      }
    }
    const mergedUnsupported = Boolean(existing?.reasoningParamUnsupported || newParamUnsupported);

    const { key, providerScope, rootUrl } = makeKey(params);
    entries.delete(key);
    entries.set(key, {
      providerScope,
      rootUrl,
      hint: {
        strippedSamplerTiers: mergedTiers,
        reasoningMode: mergedReasoning,
        reasoningParamUnsupported: mergedUnsupported,
        expiresAt: clock() + ttlMs,
      },
    });
    while (entries.size > maxEntries) {
      const oldestKey = entries.keys().next().value;
      if (oldestKey === undefined) break;
      entries.delete(oldestKey);
    }
  };

  const invalidate = (optsArg?: { providerScope?: string | null; rootUrl?: string | null }) => {
    const scope = optsArg?.providerScope ? normalizeScope(optsArg.providerScope) : "";
    const root = optsArg?.rootUrl ? normalizeRoot(optsArg.rootUrl) : "";
    if (scope) {
      for (const [k, rec] of entries.entries()) {
        if (rec.providerScope === scope) {
          entries.delete(k);
        }
      }
    } else if (root) {
      for (const [k, rec] of entries.entries()) {
        if (rec.rootUrl === root) {
          entries.delete(k);
        }
      }
    }
  };

  const clear = () => {
    entries.clear();
  };

  const size = () => entries.size;

  return {
    get,
    applyToPayload,
    recordDowngrade,
    invalidate,
    clear,
    size,
  };
}

const defaultCache = createRemoteCapabilityCache();

export function getCachedRemoteCapabilities(params: CapabilityKeyParams): RemoteCapabilityHint | null {
  return defaultCache.get(params);
}

export function applyCachedRemoteCapabilities(
  payload: Record<string, unknown>,
  params: CapabilityKeyParams & {
    disableReasoning: boolean;
    reasoningEffort?: ExplicitReasoningEffort | null;
    longForm?: boolean;
  }
): Record<string, unknown> {
  return defaultCache.applyToPayload(payload, params);
}

export function recordRemoteCapabilityDowngrade(
  params: CapabilityKeyParams & {
    initialPayload: Record<string, unknown>;
    finalPayload: Record<string, unknown>;
    disableReasoning: boolean;
    reasoningEffort?: ExplicitReasoningEffort | null;
    longForm?: boolean;
  }
): void {
  defaultCache.recordDowngrade(params);
}

export function invalidateRemoteCapabilityCache(opts?: {
  providerScope?: string | null;
  rootUrl?: string | null;
}): void {
  defaultCache.invalidate(opts);
}

export function clearRemoteCapabilityCache(): void {
  defaultCache.clear();
}
