import {
  WebGpuAdapterInfoSnapshot,
  WebGpuCapabilities,
  WebGpuErrorKind,
  WebGpuModelFit,
  WebGpuSpeedNudge,
} from "./types";
import {
  DEFAULT_WEBGPU_MODEL,
  WEBGPU_CURATED_CATALOG,
  WebGpuModelSpec,
  getWebGpuModelSpec,
  isWebGpuApiPresent,
} from "./webgpuCatalog";

export const LOW_TIER_WEBGPU_MODEL = "SmolLM2-1.7B-Instruct-q4f16_1-MLC";
export const MID_UPGRADE_WEBGPU_MODEL = "Qwen3-4B-q4f16_1-MLC";
export const HIGH_UPGRADE_WEBGPU_MODEL = "Qwen2.5-7B-Instruct-q4f16_1-MLC";

const MIB = 1024 * 1024;
const GIB = 1024 * 1024 * 1024;

export interface WebGpuProbeSignals {
  apiPresent: boolean;
  adapterFound: boolean;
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
}

export interface WebGpuSpeedSample {
  tokensPerSec: number;
  completionTokens: number;
}

const EMPTY_ADAPTER_INFO: WebGpuAdapterInfoSnapshot = {
  vendor: "",
  architecture: "",
  device: "",
  description: "",
};

function sanitizeText(val: unknown): string {
  return typeof val === "string" ? val.trim() : "";
}

function isDiscreteVendorHint(vendor: string): boolean {
  const v = vendor.toLowerCase();
  return v.includes("nvidia") || v.includes("amd");
}

function formatGiB(bytes: number): string {
  return `${(bytes / GIB).toFixed(1)} GB`;
}

export function formatBytesShort(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "Unknown";
  if (bytes >= GIB) return `${(bytes / GIB).toFixed(1)} GB`;
  if (bytes >= MIB) return `${Math.round(bytes / MIB)} MB`;
  return `${Math.round(bytes)} B`;
}

export function formatWebGpuTierLabel(tier: WebGpuCapabilities["tier"]): string {
  switch (tier) {
    case "unsupported":
      return "Unsupported";
    case "low":
      return "Constrained (1.7B recommended)";
    case "standard":
      return "Standard (3B default)";
    case "mid_4b_candidate":
      return "Capable (4B upgrade available)";
    case "high_candidate":
      return "High-VRAM Candidate (7B upgrade available)";
  }
}

export function classifyWebGpuCapabilities(signals: WebGpuProbeSignals): WebGpuCapabilities {
  const base = {
    hasShaderF16: signals.hasShaderF16,
    isFallbackAdapter: signals.isFallbackAdapter,
    maxBufferSize: signals.maxBufferSize,
    maxStorageBufferBindingSize: signals.maxStorageBufferBindingSize,
    adapterInfo: signals.adapterInfo,
    deviceMemoryGb: signals.deviceMemoryGb,
    isMobile: signals.isMobile,
    storageQuotaBytes: signals.storageQuotaBytes,
    storageUsageBytes: signals.storageUsageBytes,
    storageAvailableBytes: signals.storageAvailableBytes,
  };

  if (!signals.apiPresent) {
    const reason =
      "WebGPU is not available in this browser (note: Firefox on Linux requires dom.webgpu.enabled = true in about:config).";
    return {
      ...base,
      supported: false,
      adapterFound: false,
      reason,
      tier: "unsupported",
      recommendedDefaultModel: null,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: reason,
    };
  }

  if (!signals.adapterFound) {
    const reason = "No compatible WebGPU adapter/GPU was found.";
    return {
      ...base,
      supported: false,
      adapterFound: false,
      reason,
      tier: "unsupported",
      recommendedDefaultModel: null,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: reason,
    };
  }

  if (signals.isFallbackAdapter) {
    const reason =
      "This browser only exposed a software fallback WebGPU adapter, which is too slow for local LLM inference.";
    return {
      ...base,
      supported: false,
      adapterFound: true,
      reason,
      tier: "unsupported",
      recommendedDefaultModel: null,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: reason,
    };
  }

  if (!signals.hasShaderF16) {
    const reason =
      "This GPU/driver does not expose WebGPU shader-f16 support, which all curated WebGPU models require.";
    return {
      ...base,
      supported: false,
      adapterFound: true,
      reason,
      tier: "unsupported",
      recommendedDefaultModel: null,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: reason,
    };
  }

  // Low tier (memory- or storage-constrained)
  const lowReasons: string[] = [];
  if (signals.deviceMemoryGb !== null && signals.deviceMemoryGb <= 4) {
    lowReasons.push(`system memory hint ${signals.deviceMemoryGb} GB`);
  }
  if (signals.isMobile) {
    lowReasons.push("mobile browser form factor");
  }
  if (signals.maxStorageBufferBindingSize !== null && signals.maxStorageBufferBindingSize < 256 * MIB) {
    lowReasons.push(`storage buffer limit ${formatBytesShort(signals.maxStorageBufferBindingSize)}`);
  }
  if (signals.maxBufferSize !== null && signals.maxBufferSize < 512 * MIB) {
    lowReasons.push(`max buffer limit ${formatBytesShort(signals.maxBufferSize)}`);
  }
  if (signals.storageAvailableBytes !== null && signals.storageAvailableBytes < 3.5 * GIB) {
    lowReasons.push(`only ${formatGiB(signals.storageAvailableBytes)} free browser storage`);
  }

  if (lowReasons.length > 0) {
    return {
      ...base,
      supported: true,
      adapterFound: true,
      tier: "low",
      recommendedDefaultModel: LOW_TIER_WEBGPU_MODEL,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: `Memory/storage constrained (${lowReasons.join(", ")}); SmolLM2 1.7B is safer than 3B.`,
    };
  }

  // High / Mid candidate checks (WebLLM drops < 1 GiB storage buffer binding directly to 128 MiB)
  const meetsComputeAndMemory =
    signals.maxBufferSize !== null &&
    signals.maxBufferSize >= 1 * GIB &&
    signals.maxStorageBufferBindingSize !== null &&
    signals.maxStorageBufferBindingSize >= 1 * GIB &&
    (signals.deviceMemoryGb === null || signals.deviceMemoryGb >= 8);

  const hasHighStorageMargin =
    signals.storageAvailableBytes === null || signals.storageAvailableBytes >= 8.0 * GIB;
  const hasMidStorageMargin =
    signals.storageAvailableBytes === null || signals.storageAvailableBytes >= 5.0 * GIB;
  const hasDiscreteOrLargeBuffer =
    isDiscreteVendorHint(signals.adapterInfo.vendor) ||
    (signals.maxBufferSize !== null && signals.maxBufferSize >= 2 * GIB);

  if (meetsComputeAndMemory && hasHighStorageMargin && hasDiscreteOrLargeBuffer) {
    return {
      ...base,
      supported: true,
      adapterFound: true,
      tier: "high_candidate",
      recommendedDefaultModel: DEFAULT_WEBGPU_MODEL,
      recommendedUpgradeModel: HIGH_UPGRADE_WEBGPU_MODEL,
      recommendedUpgradeContext: 8192,
      tierReason:
        "GPU limits and storage quota look strong; Qwen 2.5 3B is the fast default, and Qwen 2.5 7B (8k ctx) is available as an opt-in upgrade.",
    };
  }

  if (meetsComputeAndMemory && hasMidStorageMargin) {
    return {
      ...base,
      supported: true,
      adapterFound: true,
      tier: "mid_4b_candidate",
      recommendedDefaultModel: DEFAULT_WEBGPU_MODEL,
      recommendedUpgradeModel: MID_UPGRADE_WEBGPU_MODEL,
      recommendedUpgradeContext: 8192,
      tierReason:
        "GPU limits support 4B models at 8k context; Qwen 2.5 3B stays default with Qwen 3 4B available as an opt-in upgrade.",
    };
  }

  return {
    ...base,
    supported: true,
    adapterFound: true,
    tier: "standard",
    recommendedDefaultModel: DEFAULT_WEBGPU_MODEL,
    recommendedUpgradeModel: null,
    recommendedUpgradeContext: null,
    tierReason: "Standard WebGPU device; Qwen 2.5 3B (4k ctx) is the balanced default.",
  };
}

function detectMobileDevice(): boolean {
  if (typeof navigator === "undefined") return false;
  const uaData = (navigator as unknown as { userAgentData?: { mobile?: boolean } }).userAgentData;
  if (typeof uaData?.mobile === "boolean") {
    return uaData.mobile;
  }
  const ua = typeof navigator.userAgent === "string" ? navigator.userAgent : "";
  const mobileUa = /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(ua);
  const coarsePointer =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(pointer: coarse)").matches;
  return mobileUa && (coarsePointer || !/Macintosh|Windows|Linux x86_64/i.test(ua));
}

export async function probeWebGpuCapabilities(): Promise<WebGpuCapabilities> {
  const apiPresent = isWebGpuApiPresent();
  const deviceMemoryRaw =
    typeof navigator !== "undefined"
      ? (navigator as unknown as { deviceMemory?: unknown }).deviceMemory
      : undefined;
  const deviceMemoryGb =
    typeof deviceMemoryRaw === "number" && Number.isFinite(deviceMemoryRaw) && deviceMemoryRaw > 0
      ? deviceMemoryRaw
      : null;
  const isMobile = detectMobileDevice();

  let storageQuotaBytes: number | null = null;
  let storageUsageBytes: number | null = null;
  let storageAvailableBytes: number | null = null;
  try {
    if (typeof navigator !== "undefined" && navigator.storage?.estimate) {
      const est = await navigator.storage.estimate();
      if (typeof est.quota === "number" && Number.isFinite(est.quota) && est.quota >= 0) {
        storageQuotaBytes = est.quota;
      }
      if (typeof est.usage === "number" && Number.isFinite(est.usage) && est.usage >= 0) {
        storageUsageBytes = est.usage;
      }
      if (storageQuotaBytes !== null) {
        storageAvailableBytes = Math.max(0, storageQuotaBytes - (storageUsageBytes ?? 0));
      }
    }
  } catch {
    // Storage estimate may be unavailable or blocked in private browsing.
  }

  if (!apiPresent) {
    return classifyWebGpuCapabilities({
      apiPresent: false,
      adapterFound: false,
      hasShaderF16: false,
      isFallbackAdapter: false,
      maxBufferSize: null,
      maxStorageBufferBindingSize: null,
      adapterInfo: EMPTY_ADAPTER_INFO,
      deviceMemoryGb,
      isMobile,
      storageQuotaBytes,
      storageUsageBytes,
      storageAvailableBytes,
    });
  }

  try {
    const gpu = (navigator as unknown as { gpu: { requestAdapter: (opts?: { powerPreference?: string }) => Promise<any> } }).gpu;
    const adapter = await gpu.requestAdapter({ powerPreference: "high-performance" });
    if (!adapter) {
      return classifyWebGpuCapabilities({
        apiPresent: true,
        adapterFound: false,
        hasShaderF16: false,
        isFallbackAdapter: false,
        maxBufferSize: null,
        maxStorageBufferBindingSize: null,
        adapterInfo: EMPTY_ADAPTER_INFO,
        deviceMemoryGb,
        isMobile,
        storageQuotaBytes,
        storageUsageBytes,
        storageAvailableBytes,
      });
    }

    let rawInfo: Record<string, unknown> | null =
      adapter.info && typeof adapter.info === "object" ? adapter.info : null;
    if (!rawInfo && typeof adapter.requestAdapterInfo === "function") {
      try {
        rawInfo = await adapter.requestAdapterInfo();
      } catch {
        rawInfo = null;
      }
    }

    const adapterInfo: WebGpuAdapterInfoSnapshot = {
      vendor: sanitizeText(rawInfo?.vendor),
      architecture: sanitizeText(rawInfo?.architecture),
      device: sanitizeText(rawInfo?.device),
      description: sanitizeText(rawInfo?.description),
    };

    const isFallbackAdapter = Boolean(
      (rawInfo && rawInfo.isFallbackAdapter === true) || adapter.isFallbackAdapter === true
    );
    const hasShaderF16 = Boolean(
      adapter.features && typeof adapter.features.has === "function" && adapter.features.has("shader-f16")
    );
    const maxBufferSize =
      typeof adapter.limits?.maxBufferSize === "number" && Number.isFinite(adapter.limits.maxBufferSize)
        ? adapter.limits.maxBufferSize
        : null;
    const maxStorageBufferBindingSize =
      typeof adapter.limits?.maxStorageBufferBindingSize === "number" &&
      Number.isFinite(adapter.limits.maxStorageBufferBindingSize)
        ? adapter.limits.maxStorageBufferBindingSize
        : null;

    return classifyWebGpuCapabilities({
      apiPresent: true,
      adapterFound: true,
      hasShaderF16,
      isFallbackAdapter,
      maxBufferSize,
      maxStorageBufferBindingSize,
      adapterInfo,
      deviceMemoryGb,
      isMobile,
      storageQuotaBytes,
      storageUsageBytes,
      storageAvailableBytes,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Failed to initialize WebGPU adapter.";
    return {
      supported: false,
      adapterFound: false,
      reason: message,
      hasShaderF16: false,
      isFallbackAdapter: false,
      maxBufferSize: null,
      maxStorageBufferBindingSize: null,
      adapterInfo: EMPTY_ADAPTER_INFO,
      deviceMemoryGb,
      isMobile,
      storageQuotaBytes,
      storageUsageBytes,
      storageAvailableBytes,
      tier: "unsupported",
      recommendedDefaultModel: null,
      recommendedUpgradeModel: null,
      recommendedUpgradeContext: null,
      tierReason: message,
    };
  }
}

export async function checkWebGpuAdapter(): Promise<{
  supported: boolean;
  reason?: string;
  capabilities: WebGpuCapabilities;
}> {
  const capabilities = await probeWebGpuCapabilities();
  return {
    supported: capabilities.supported,
    reason: capabilities.reason,
    capabilities,
  };
}

export function assessWebGpuModelFit(
  spec: WebGpuModelSpec,
  capabilities: WebGpuCapabilities | null | undefined,
  isCached: boolean
): WebGpuModelFit {
  if (!capabilities) {
    return { status: "compatible", isCached };
  }

  if (!capabilities.supported || capabilities.tier === "unsupported") {
    return {
      status: "incompatible",
      reason: capabilities.reason || "WebGPU is unavailable in this browser.",
      isCached,
    };
  }

  // Already-cached models do not need free storage quota to download again.
  if (!isCached && capabilities.storageAvailableBytes !== null) {
    const requiredBytes = spec.size_mb * MIB * 1.4;
    if (capabilities.storageAvailableBytes < requiredBytes) {
      return {
        status: "risky",
        reason: `Tight storage: needs ~${(requiredBytes / GIB).toFixed(1)} GB free browser cache (estimated ${formatGiB(capabilities.storageAvailableBytes)} available).`,
        isCached,
      };
    }
  }

  const normalizedName = spec.name.toLowerCase();
  const isRecommendedDefault =
    capabilities.recommendedDefaultModel?.toLowerCase() === normalizedName;
  const isRecommendedUpgrade =
    capabilities.recommendedUpgradeModel?.toLowerCase() === normalizedName;

  if (capabilities.tier === "low") {
    if (isRecommendedDefault) {
      return { status: "recommended", isCached };
    }
    if (spec.size_mb > 2000) {
      return {
        status: "risky",
        reason: "Device appears memory-constrained; models >2 GB may crash WebGPU.",
        isCached,
      };
    }
    return { status: "compatible", isCached };
  }

  const below1GibStorageBinding =
    capabilities.maxStorageBufferBindingSize !== null &&
    capabilities.maxStorageBufferBindingSize < 1 * GIB;
  const lacksHighVramHardware =
    below1GibStorageBinding ||
    capabilities.maxBufferSize === null ||
    capabilities.maxBufferSize < 1 * GIB ||
    capabilities.maxStorageBufferBindingSize === null ||
    (capabilities.deviceMemoryGb !== null && capabilities.deviceMemoryGb < 8);

  if (lacksHighVramHardware && spec.size_mb > 3500) {
    return {
      status: "risky",
      reason: below1GibStorageBinding
        ? "Adapter maxStorageBufferBindingSize is under 1 GB; WebLLM falls back to 128 MB binding mode, risking OOM on 7B/8B models."
        : "High VRAM risk: 7B/8B models require ~5 GB+ VRAM and may exceed this device's limits.",
      isCached,
    };
  }

  if (isRecommendedDefault || isRecommendedUpgrade) {
    return { status: "recommended", isCached };
  }

  return { status: "compatible", isCached };
}

export function classifyWebGpuError(err: unknown): WebGpuErrorKind {
  const name =
    err && typeof err === "object" && "name" in err
      ? String((err as { name?: unknown }).name || "")
      : "";
  const message =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : String(err || "");
  const combined = `${name} ${message}`.toLowerCase();

  if (
    name === "DeviceLostError" ||
    combined.includes("devicelosterror") ||
    combined.includes("device was lost") ||
    combined.includes("device lost") ||
    combined.includes("out of memory") ||
    combined.includes("(oom)") ||
    /\boom\b/.test(combined) ||
    combined.includes("createbuffer") ||
    combined.includes("mapasync") ||
    combined.includes("vk_error_out_of_device_memory") ||
    combined.includes("buffer allocation")
  ) {
    return "oom_or_device_lost";
  }

  if (
    name === "QuotaExceededError" ||
    combined.includes("quotaexceeded") ||
    combined.includes("storage quota") ||
    combined.includes("quota")
  ) {
    return "storage_quota";
  }

  if (
    combined.includes("shader-f16") ||
    combined.includes("webgpu is not") ||
    combined.includes("no compatible webgpu") ||
    combined.includes("software fallback") ||
    combined.includes("webgpu adapter") ||
    combined.includes("requestadapter") ||
    combined.includes("not supported in this browser") ||
    (combined.includes("feature") && combined.includes("not supported"))
  ) {
    return "shader_unsupported";
  }

  return "unknown";
}

export function mapWebGpuRelayErrorCode(
  err: unknown
): "inference_failed" | "webgpu_unsupported" {
  const kind = classifyWebGpuError(err);
  if (kind === "shader_unsupported") {
    return "webgpu_unsupported";
  }
  return "inference_failed";
}

export function recommendFallbackModel(failedModel: string | null | undefined): string | null {
  if (!failedModel) return DEFAULT_WEBGPU_MODEL;
  const spec = getWebGpuModelSpec(failedModel);
  if (spec) {
    if (spec.size_mb >= 3000) {
      return DEFAULT_WEBGPU_MODEL;
    }
    if (spec.size_mb >= 1850) {
      return LOW_TIER_WEBGPU_MODEL;
    }
    return null;
  }
  const lower = failedModel.toLowerCase();
  if (lower.includes("1.7b") || lower.includes("360m") || lower.includes("1b")) {
    return null;
  }
  if (lower.includes("7b") || lower.includes("8b") || lower.includes("4b")) {
    return DEFAULT_WEBGPU_MODEL;
  }
  return LOW_TIER_WEBGPU_MODEL;
}

export function recordWebGpuSpeedSample(
  existing: readonly WebGpuSpeedSample[],
  sample: { completionTokens: number | null; evalDurationMs: number },
  maxSamples = 8
): WebGpuSpeedSample[] {
  if (
    sample.completionTokens === null ||
    !Number.isFinite(sample.completionTokens) ||
    sample.completionTokens < 30 ||
    !Number.isFinite(sample.evalDurationMs) ||
    sample.evalDurationMs < 200
  ) {
    return [...existing];
  }
  const tokensPerSec = sample.completionTokens / (sample.evalDurationMs / 1000);
  if (!Number.isFinite(tokensPerSec) || tokensPerSec <= 0) {
    return [...existing];
  }
  const next = [
    ...existing,
    { tokensPerSec, completionTokens: sample.completionTokens },
  ];
  return next.length > maxSamples ? next.slice(next.length - maxSamples) : next;
}

export function computeMedian(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) {
    return sorted[mid];
  }
  return (sorted[mid - 1] + sorted[mid]) / 2;
}

export function evaluateWebGpuSpeedNudge(params: {
  model: string;
  samples: readonly WebGpuSpeedSample[];
  capabilities: WebGpuCapabilities | null | undefined;
}): WebGpuSpeedNudge | null {
  const { model, samples, capabilities } = params;
  if (!capabilities || !capabilities.supported || samples.length < 2) {
    return null;
  }
  const median = computeMedian(samples.map((s) => s.tokensPerSec));
  if (median === null) return null;

  const spec = getWebGpuModelSpec(model);
  const sizeMb = spec?.size_mb ?? 2505;
  const roundedMedian = Math.round(median * 10) / 10;

  // Fast <=3B model on a capable candidate device -> suggest opt-in upgrade
  if (
    sizeMb <= 2600 &&
    (capabilities.tier === "high_candidate" || capabilities.tier === "mid_4b_candidate") &&
    capabilities.recommendedUpgradeModel &&
    median >= 35
  ) {
    const targetModel = capabilities.recommendedUpgradeModel;
    const targetSpec = getWebGpuModelSpec(targetModel);
    return {
      direction: "upgrade",
      currentModel: model,
      targetModel,
      targetContextSize: capabilities.recommendedUpgradeContext ?? targetSpec?.maxContextTokens ?? 8192,
      medianTokensPerSec: roundedMedian,
      reason: `${spec?.label ?? model} is averaging ${roundedMedian} tok/s on this GPU. Try ${targetSpec?.label ?? targetModel} for richer responses.`,
    };
  }

  // Slow >=4B model -> suggest downgrading back to 3B
  if (sizeMb >= 3000 && median < 6) {
    return {
      direction: "downgrade",
      currentModel: model,
      targetModel: DEFAULT_WEBGPU_MODEL,
      targetContextSize: 4096,
      medianTokensPerSec: roundedMedian,
      reason: `${spec?.label ?? model} is decoding at ${roundedMedian} tok/s. Switch to Qwen 2.5 3B for much faster turns.`,
    };
  }

  return null;
}

export async function probeCachedWebGpuModels(
  modelNames: readonly string[] = WEBGPU_CURATED_CATALOG.map((m) => m.name),
  cacheChecker?: (modelId: string) => Promise<boolean>
): Promise<{ cached: Set<string>; ok: boolean }> {
  const cached = new Set<string>();
  if (modelNames.length === 0) return { cached, ok: true };

  let checkFn = cacheChecker;
  if (!checkFn) {
    if (typeof caches === "undefined") {
      return { cached, ok: false };
    }
    try {
      const webllm = await import("@mlc-ai/web-llm");
      if (typeof webllm.hasModelInCache !== "function") {
        return { cached, ok: false };
      }
      checkFn = (id: string) => webllm.hasModelInCache(id);
    } catch {
      return { cached, ok: false };
    }
  }

  let succeededChecks = 0;
  const results = await Promise.all(
    modelNames.map(async (id) => {
      try {
        const hit = await checkFn!(id);
        succeededChecks += 1;
        return hit ? id : null;
      } catch {
        // hasModelInCache throws ModelNotFoundError if an ID is absent from prebuiltAppConfig.
        return null;
      }
    })
  );

  for (const hit of results) {
    if (hit) cached.add(hit);
  }
  return { cached, ok: succeededChecks > 0 };
}

export async function getCachedWebGpuModels(
  modelNames: readonly string[] = WEBGPU_CURATED_CATALOG.map((m) => m.name),
  cacheChecker?: (modelId: string) => Promise<boolean>
): Promise<Set<string>> {
  const res = await probeCachedWebGpuModels(modelNames, cacheChecker);
  return res.cached;
}
