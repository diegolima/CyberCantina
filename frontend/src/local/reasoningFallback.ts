import type { ExplicitReasoningEffort } from "../types";
import { clampEffortToSupported } from "../utils/reasoningEffort";
import { isNonSamplerBadRequestError } from "./remoteCapabilityCache";
import {
  extractOllamaUsage,
  type RelayDriverResult,
  type RelayLlmOptions,
} from "./types";

/** Resolve effective reasoning effort from relay request options (preserving `disable_reasoning` compat). */
export function resolveRelayReasoningEffort(
  options: Pick<RelayLlmOptions, "reasoning_effort" | "disable_reasoning">
): ExplicitReasoningEffort | null {
  if ("reasoning_effort" in options && options.reasoning_effort !== undefined) {
    return options.reasoning_effort ?? null;
  }
  return options.disable_reasoning ? "off" : null;
}

/**
 * OpenRouter / NanoGPT reasoning-suppression payload selection and 400 retry step-down ladder.
 */
export function selectInitialDisableReasoning(
  supportedEfforts?: string[] | null
): Record<string, unknown> {
  const efforts = new Set(
    (supportedEfforts ?? [])
      .map((e) => String(e).trim().toLowerCase())
      .filter(Boolean)
  );
  if (efforts.size > 0) {
    if (efforts.has("none")) return { effort: "none" };
    if (efforts.has("minimal")) return { effort: "minimal", exclude: true };
    if (efforts.has("low")) return { effort: "low", exclude: true };
    return { exclude: true };
  }
  return { effort: "none" };
}

/** Build OpenRouter / NanoGPT `reasoning` payload object for any explicit effort. */
export function selectReasoningObjectPayload(
  effort: ExplicitReasoningEffort,
  supportedEfforts?: readonly string[] | null
): Record<string, unknown> {
  if (effort === "off") {
    return selectInitialDisableReasoning(supportedEfforts ? [...supportedEfforts] : null);
  }
  const clamped = clampEffortToSupported(effort, supportedEfforts);
  return { effort: clamped, exclude: true };
}

export function nextReasoningFallbackPayload(
  activePayload: Record<string, unknown>,
  errTextLower: string,
  isSuppressMode = true
): Record<string, unknown> | null {
  if (
    !("reasoning" in activePayload) ||
    (!errTextLower.includes("reasoning") &&
      !errTextLower.includes("effort") &&
      !errTextLower.includes("thinking") &&
      !errTextLower.includes("exclude"))
  ) {
    return null;
  }
  const reasoning = activePayload.reasoning as Record<string, unknown> | undefined;
  if (!isSuppressMode) {
    if (reasoning && typeof reasoning.effort === "string" && reasoning.exclude) {
      return { ...activePayload, reasoning: { effort: reasoning.effort } };
    }
    const retry = { ...activePayload };
    delete retry.reasoning;
    return retry;
  }
  const effort =
    reasoning && typeof reasoning.effort === "string"
      ? reasoning.effort.trim().toLowerCase()
      : "";
  if (effort === "none") {
    return { ...activePayload, reasoning: { effort: "minimal", exclude: true } };
  }
  if (effort === "minimal") {
    return { ...activePayload, reasoning: { effort: "low", exclude: true } };
  }
  if (effort === "low") {
    return { ...activePayload, reasoning: { exclude: true } };
  }
  const retry = { ...activePayload };
  delete retry.reasoning;
  return retry;
}

/** Apply `reasoning_effort` onto generic OpenAI-compatible or AI Horde payloads. */
export function applyGenericOpenAiReasoning(
  payload: Record<string, unknown>,
  effort: ExplicitReasoningEffort,
  supportedParameters?: readonly string[] | null,
  isAiHorde = false
): void {
  if (effort === "off") {
    const params = new Set(
      (supportedParameters ?? []).map((p) => String(p).trim().toLowerCase()).filter(Boolean)
    );
    if (isAiHorde || params.has("reasoning_effort")) {
      payload.reasoning_effort = "none";
    }
    return;
  }
  payload.reasoning_effort = effort;
}

/** Strip `reasoning_effort` on HTTP 400/422 unless the error is a non-sampler fatal failure. */
export function stripGenericReasoningEffort(
  activePayload: Record<string, unknown>,
  errTextLower: string
): Record<string, unknown> | null {
  if (!("reasoning_effort" in activePayload) || isNonSamplerBadRequestError(errTextLower)) {
    return null;
  }
  const retry = { ...activePayload };
  delete retry.reasoning_effort;
  return retry;
}

/** Map effective reasoning policy to Ollama `/api/chat` `think` value (`undefined` omits). */
export function mapOllamaThinkValue(
  effort: ExplicitReasoningEffort | null
): boolean | string | undefined {
  if (effort === null) return undefined;
  if (effort === "off") return false;
  if (effort === "minimal") return "low";
  return effort;
}

/** Step down Ollama `think` parameter on HTTP 400: string effort -> `true` -> omit. */
export function nextOllamaThinkRetry(
  activePayload: Record<string, unknown>
): Record<string, unknown> | null {
  if (typeof activePayload.think === "string") {
    return { ...activePayload, think: true };
  }
  if ("think" in activePayload) {
    const retry = { ...activePayload };
    delete retry.think;
    return retry;
  }
  return null;
}

/** Estimate thinking tokens (~4 chars/token) from raw thinking text. */
export function estimateThinkingTokens(thinkingText: unknown): number | null {
  if (typeof thinkingText !== "string") return null;
  const trimmed = thinkingText.trim();
  if (!trimmed) return null;
  return Math.max(1, Math.floor(trimmed.length / 4));
}

/** Extract provider-reported reasoning_tokens from OpenAI/OpenRouter/Anthropic usage objects. */
export function extractOpenAiReasoningTokens(usage: any): number | null {
  if (!usage || typeof usage !== "object") return null;
  const candidates = [
    usage.completion_tokens_details?.reasoning_tokens,
    usage.output_tokens_details?.reasoning_tokens,
    usage.reasoning_tokens,
  ];
  let sawZero = false;
  for (const val of candidates) {
    if (typeof val !== "number" || !Number.isFinite(val) || val < 0) continue;
    const n = Math.floor(val);
    if (n > 0) return n;
    sawZero = true;
  }
  return sawZero ? 0 : null;
}

function coerceNonnegInt(val: unknown): number | null {
  if (typeof val !== "number" || !Number.isFinite(val) || val < 0) return null;
  return Math.floor(val);
}

function pickCacheTokenCount(candidates: readonly unknown[]): number | null {
  let sawZero = false;
  for (const candidate of candidates) {
    const coerced = coerceNonnegInt(candidate);
    if (coerced === null) continue;
    if (coerced > 0) return coerced;
    sawZero = true;
  }
  return sawZero ? 0 : null;
}

export function extractCacheUsage(usage: any): {
  cache_read_tokens: number | null;
  cache_creation_tokens: number | null;
} {
  if (!usage || typeof usage !== "object") {
    return { cache_read_tokens: null, cache_creation_tokens: null };
  }
  const details =
    usage.prompt_tokens_details && typeof usage.prompt_tokens_details === "object"
      ? usage.prompt_tokens_details
      : {};
  return {
    cache_read_tokens: pickCacheTokenCount([
      details.cached_tokens,
      usage.cache_read_input_tokens,
      usage.cached_tokens,
    ]),
    cache_creation_tokens: pickCacheTokenCount([
      usage.cache_creation_input_tokens,
      usage.cache_write_tokens,
      details.cache_write_tokens,
    ]),
  };
}

export async function readOllamaNdjsonStream(
  resp: Response,
  onChunk: (delta: string) => void
): Promise<RelayDriverResult> {
  if (!resp.body) {
    const err = new Error("Ollama streaming response had no body.");
    (err as Error & { code?: string }).code = "inference_failed";
    throw err;
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let fullContent = "";
  let thinkingChars = 0;
  let doneReason: string | null = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nl = buffer.indexOf("\n");
    while (nl !== -1) {
      const line = buffer.slice(0, nl).trim();
      buffer = buffer.slice(nl + 1);
      if (line) {
        try {
          const chunk = JSON.parse(line);
          const tDelta = chunk?.message?.thinking;
          if (typeof tDelta === "string" && tDelta.length > 0) thinkingChars += tDelta.length;
          const delta = chunk?.message?.content;
          if (typeof delta === "string" && delta.length > 0) {
            fullContent += delta;
            onChunk(delta);
          }
          if (chunk?.done) {
            return {
              content: fullContent,
              done_reason: chunk?.done_reason || null,
              reasoning_tokens: thinkingChars > 0 ? Math.max(1, Math.floor(thinkingChars / 4)) : null,
              ...extractOllamaUsage(chunk),
            };
          }
        } catch {
          // ignore partial NDJSON line
        }
      }
      nl = buffer.indexOf("\n");
    }
  }
  if (buffer.trim()) {
    try {
      const chunk = JSON.parse(buffer.trim());
      const tDelta = chunk?.message?.thinking;
      if (typeof tDelta === "string" && tDelta.length > 0) thinkingChars += tDelta.length;
      const delta = chunk?.message?.content;
      if (typeof delta === "string" && delta.length > 0) {
        fullContent += delta;
        onChunk(delta);
      }
      doneReason = chunk?.done_reason || doneReason;
    } catch {
      // ignore trailing bytes
    }
  }
  return {
    content: fullContent,
    done_reason: doneReason,
    reasoning_tokens: thinkingChars > 0 ? Math.max(1, Math.floor(thinkingChars / 4)) : null,
  };
}
