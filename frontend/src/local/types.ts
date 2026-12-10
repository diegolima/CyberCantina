import type {
  ExplicitReasoningEffort,
  PromptCacheTtl,
  ProviderModelInfo,
  SamplerPresetId,
} from "../types";

export interface RelayLlmOptions {
  temperature: number;
  max_tokens: number;
  context_size?: number | null;
  keep_alive?: string | number;
  json_mode?: boolean;
  json_schema?: Record<string, unknown> | null;
  disable_reasoning?: boolean;
  reasoning_effort?: ExplicitReasoningEffort | null;
  tools?: Record<string, unknown>[];
  prompt_cache_ttl?: PromptCacheTtl;
  cache_breakpoints?: number[];
  samplers?: Record<string, number>;
  sampler_preset?: SamplerPresetId | null;
  long_form?: boolean;
  reasoning_supported_efforts?: string[];
  supported_parameters?: string[];
}

export interface RelayLlmMessage {
  role: string;
  content?: string | null;
  [key: string]: unknown;
}

export type RelayDriver =
  | "browser_ollama"
  | "webgpu"
  | "ollama"
  | "openai_compat"
  | "openrouter"
  | "aihorde"
  | "nanogpt";

export interface RelayLlmRequest {
  type: "llm.request";
  request_id: string;
  driver: RelayDriver;
  provider_id?: string | null;
  mode: "complete" | "stream";
  base_url?: string;
  model: string;
  messages: RelayLlmMessage[];
  options: RelayLlmOptions;
}

export interface RelayProbeRequest {
  type: "probe.request";
  request_id: string;
  driver: RelayDriver;
  provider_id?: string | null;
  base_url?: string;
}

export interface RelayDriverResult {
  content: string;
  thinking?: string;
  done_reason?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  reasoning_tokens?: number | null;
  cache_read_tokens?: number | null;
  cache_creation_tokens?: number | null;
  eval_duration_ms?: number | null;
  cost_usd?: number | null;
  tool_calls?: Record<string, unknown>[];
}

export function nsToMs(ns: unknown): number | null {
  if (typeof ns !== "number" || !Number.isFinite(ns) || ns <= 0) return null;
  return Math.max(1, Math.round(ns / 1_000_000));
}

export function extractCostUsd(raw: unknown): number | null {
  if (typeof raw !== "number" || !Number.isFinite(raw) || raw < 0) return null;
  return raw;
}

export function extractOllamaUsage(payload: any): {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  eval_duration_ms: number | null;
} {
  return {
    prompt_tokens: typeof payload?.prompt_eval_count === "number" ? payload.prompt_eval_count : null,
    completion_tokens: typeof payload?.eval_count === "number" ? payload.eval_count : null,
    eval_duration_ms: nsToMs(payload?.eval_duration),
  };
}

export interface WebGpuProgress {
  model: string;
  progress: number; // 0..1
  text: string;
}

export interface ContextClampNotice {
  model: string;
  requestedContext: number;
  effectiveContext: number;
}

export type WebGpuTier =
  | "unsupported"
  | "low"
  | "standard"
  | "mid_4b_candidate"
  | "high_candidate";

export interface WebGpuAdapterInfoSnapshot {
  vendor: string;
  architecture: string;
  device: string;
  description: string;
}

export interface WebGpuCapabilities {
  supported: boolean;
  adapterFound: boolean;
  reason?: string;
  hasShaderF16: boolean;
  isFallbackAdapter: boolean;
  maxBufferSize: number | null;
  maxStorageBufferBindingSize: number | null;
  adapterInfo: WebGpuAdapterInfoSnapshot;
  deviceMemoryGb: number | null;
  isMobile: boolean;
  storageQuotaBytes: number | null;
  storageUsageBytes: number | null;
  storageAvailableBytes: number | null;
  tier: WebGpuTier;
  recommendedDefaultModel: string | null;
  recommendedUpgradeModel: string | null;
  recommendedUpgradeContext: number | null;
  tierReason: string;
}

export type WebGpuModelFitStatus =
  | "recommended"
  | "compatible"
  | "risky"
  | "incompatible";

export interface WebGpuModelFit {
  status: WebGpuModelFitStatus;
  reason?: string;
  isCached: boolean;
}

export type WebGpuErrorKind =
  | "oom_or_device_lost"
  | "storage_quota"
  | "shader_unsupported"
  | "unknown";

export interface WebGpuFailureRecovery {
  model: string;
  kind: WebGpuErrorKind;
  message: string;
  fallbackModel: string | null;
}

export interface WebGpuSpeedMetrics {
  model: string;
  promptTokens: number | null;
  completionTokens: number | null;
  evalDurationMs: number;
  tokensPerSec: number | null;
}

export interface WebGpuSpeedNudge {
  direction: "upgrade" | "downgrade";
  currentModel: string;
  targetModel: string;
  targetContextSize: number;
  medianTokensPerSec: number;
  reason: string;
}

export interface BrowserOllamaProbeOutcome {
  reachable: boolean;
  protocol: "ollama_native" | "openai_compat" | null;
  models: ProviderModelInfo[];
  error_code: "connect_refused" | "timeout" | "not_found" | "bad_payload" | "unknown" | null;
  error: string | null;
  needsCorsOrLnaSetup?: boolean;
  corsConfirmed?: boolean;
}
