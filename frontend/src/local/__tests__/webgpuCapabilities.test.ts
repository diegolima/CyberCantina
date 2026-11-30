import { describe, expect, it } from "vitest";
import {
  HIGH_UPGRADE_WEBGPU_MODEL,
  LOW_TIER_WEBGPU_MODEL,
  MID_UPGRADE_WEBGPU_MODEL,
  WebGpuProbeSignals,
  WebGpuSpeedSample,
  assessWebGpuModelFit,
  classifyWebGpuCapabilities,
  classifyWebGpuError,
  evaluateWebGpuSpeedNudge,
  getCachedWebGpuModels,
  mapWebGpuRelayErrorCode,
  probeCachedWebGpuModels,
  recommendFallbackModel,
  recordWebGpuSpeedSample,
} from "../webgpuCapabilities";
import { DEFAULT_WEBGPU_MODEL, getWebGpuModelSpec } from "../webgpuCatalog";

const MIB = 1024 * 1024;
const GIB = 1024 * 1024 * 1024;

function makeSignals(overrides: Partial<WebGpuProbeSignals> = {}): WebGpuProbeSignals {
  return {
    apiPresent: true,
    adapterFound: true,
    hasShaderF16: true,
    isFallbackAdapter: false,
    maxBufferSize: 2 * GIB,
    maxStorageBufferBindingSize: 1 * GIB,
    adapterInfo: {
      vendor: "nvidia",
      architecture: "ada-lovelace",
      device: "",
      description: "",
    },
    deviceMemoryGb: 8,
    isMobile: false,
    storageQuotaBytes: 20 * GIB,
    storageUsageBytes: 1 * GIB,
    storageAvailableBytes: 19 * GIB,
    ...overrides,
  };
}

describe("classifyWebGpuCapabilities", () => {
  it("marks WebGPU unsupported when API is missing, adapter missing, fallback, or shader-f16 absent", () => {
    const noApi = classifyWebGpuCapabilities(makeSignals({ apiPresent: false }));
    expect(noApi.supported).toBe(false);
    expect(noApi.tier).toBe("unsupported");

    const noAdapter = classifyWebGpuCapabilities(makeSignals({ adapterFound: false }));
    expect(noAdapter.supported).toBe(false);
    expect(noAdapter.tier).toBe("unsupported");

    const fallback = classifyWebGpuCapabilities(makeSignals({ isFallbackAdapter: true }));
    expect(fallback.supported).toBe(false);
    expect(fallback.tier).toBe("unsupported");
    expect(fallback.reason).toContain("software fallback");

    const noF16 = classifyWebGpuCapabilities(makeSignals({ hasShaderF16: false }));
    expect(noF16.supported).toBe(false);
    expect(noF16.tier).toBe("unsupported");
    expect(noF16.reason).toContain("shader-f16");
  });

  it("classifies low tier when deviceMemory <= 4, mobile, tight buffer limits, or low storage", () => {
    expect(classifyWebGpuCapabilities(makeSignals({ deviceMemoryGb: 4 })).tier).toBe("low");
    expect(classifyWebGpuCapabilities(makeSignals({ isMobile: true })).tier).toBe("low");
    expect(
      classifyWebGpuCapabilities(makeSignals({ maxStorageBufferBindingSize: 128 * MIB })).tier
    ).toBe("low");
    expect(classifyWebGpuCapabilities(makeSignals({ maxBufferSize: 256 * MIB })).tier).toBe("low");
    expect(
      classifyWebGpuCapabilities(makeSignals({ storageAvailableBytes: 3.0 * GIB })).tier
    ).toBe("low");

    const low = classifyWebGpuCapabilities(makeSignals({ deviceMemoryGb: 4 }));
    expect(low.recommendedDefaultModel).toBe(LOW_TIER_WEBGPU_MODEL);
    expect(low.recommendedUpgradeModel).toBeNull();
  });

  it("requires maxStorageBufferBindingSize >= 1 GiB (never promotes 512 MiB to mid_4b or high)", () => {
    const cap512 = classifyWebGpuCapabilities(
      makeSignals({
        maxBufferSize: 2 * GIB,
        maxStorageBufferBindingSize: 512 * MIB,
      })
    );
    expect(cap512.tier).toBe("standard");
    expect(cap512.recommendedDefaultModel).toBe(DEFAULT_WEBGPU_MODEL);
    expect(cap512.recommendedUpgradeModel).toBeNull();
  });

  it("classifies high_candidate on strong desktop GPUs with >= 8 GiB storage and discrete/2GiB signal", () => {
    const cap = classifyWebGpuCapabilities(makeSignals());
    expect(cap.tier).toBe("high_candidate");
    expect(cap.recommendedDefaultModel).toBe(DEFAULT_WEBGPU_MODEL);
    expect(cap.recommendedUpgradeModel).toBe(HIGH_UPGRADE_WEBGPU_MODEL);
    expect(cap.recommendedUpgradeContext).toBe(8192);
  });

  it("classifies mid_4b_candidate when storage is 5..8 GiB or vendor is non-discrete with 1 GiB buffer", () => {
    const tightStorage = classifyWebGpuCapabilities(
      makeSignals({ storageAvailableBytes: 6.0 * GIB })
    );
    expect(tightStorage.tier).toBe("mid_4b_candidate");
    expect(tightStorage.recommendedUpgradeModel).toBe(MID_UPGRADE_WEBGPU_MODEL);
    expect(tightStorage.recommendedUpgradeContext).toBe(8192);

    const apple1GiB = classifyWebGpuCapabilities(
      makeSignals({
        adapterInfo: { vendor: "apple", architecture: "metal-3", device: "", description: "" },
        maxBufferSize: 1 * GIB,
        maxStorageBufferBindingSize: 1 * GIB,
        deviceMemoryGb: null, // Safari omits navigator.deviceMemory
        storageAvailableBytes: 12 * GIB,
      })
    );
    expect(apple1GiB.tier).toBe("mid_4b_candidate");
    expect(apple1GiB.recommendedUpgradeModel).toBe(MID_UPGRADE_WEBGPU_MODEL);
  });
});

describe("assessWebGpuModelFit", () => {
  it("suppresses storage-quota risky warning when isCached === true", () => {
    const spec7b = getWebGpuModelSpec(HIGH_UPGRADE_WEBGPU_MODEL)!;
    const cap = classifyWebGpuCapabilities(
      makeSignals({
        storageAvailableBytes: 4.0 * GIB, // < 5107 MB * 1.4 (~7.0 GB)
      })
    );
    const uncachedFit = assessWebGpuModelFit(spec7b, cap, false);
    expect(uncachedFit.status).toBe("risky");
    expect(uncachedFit.reason).toContain("Tight storage");

    const cachedFit = assessWebGpuModelFit(spec7b, cap, true);
    expect(cachedFit.status).not.toBe("risky");
    expect(cachedFit.isCached).toBe(true);
  });

  it("flags 3B as risky on low-tier and 7B as risky when maxStorageBufferBindingSize < 1 GiB", () => {
    const spec3b = getWebGpuModelSpec(DEFAULT_WEBGPU_MODEL)!;
    const lowCap = classifyWebGpuCapabilities(makeSignals({ deviceMemoryGb: 4 }));
    expect(assessWebGpuModelFit(spec3b, lowCap, false).status).toBe("risky");

    const spec7b = getWebGpuModelSpec(HIGH_UPGRADE_WEBGPU_MODEL)!;
    const std512Cap = classifyWebGpuCapabilities(
      makeSignals({ maxStorageBufferBindingSize: 512 * MIB })
    );
    const fit = assessWebGpuModelFit(spec7b, std512Cap, true);
    expect(fit.status).toBe("risky");
    expect(fit.reason).toContain("128 MB");
  });
});

describe("getCachedWebGpuModels", () => {
  it("tolerates per-model ModelNotFoundError rejections without aborting the batch", async () => {
    const result = await getCachedWebGpuModels(
      [DEFAULT_WEBGPU_MODEL, "Unknown-Model-ID", HIGH_UPGRADE_WEBGPU_MODEL],
      async (id) => {
        if (id === "Unknown-Model-ID") {
          throw new Error("ModelNotFoundError: Unknown-Model-ID");
        }
        return id === DEFAULT_WEBGPU_MODEL;
      }
    );
    expect(result.has(DEFAULT_WEBGPU_MODEL)).toBe(true);
    expect(result.has("Unknown-Model-ID")).toBe(false);
    expect(result.has(HIGH_UPGRADE_WEBGPU_MODEL)).toBe(false);
  });

  it("probeCachedWebGpuModels reports ok: false when all checks reject or cache API is unavailable", async () => {
    const failed = await probeCachedWebGpuModels(
      [DEFAULT_WEBGPU_MODEL],
      async () => {
        throw new Error("CacheStorage unavailable");
      }
    );
    expect(failed.ok).toBe(false);
    expect(failed.cached.size).toBe(0);
  });
});

describe("classifyWebGpuError, mapWebGpuRelayErrorCode & recommendFallbackModel", () => {
  it("classifies WebLLM DeviceLostError as oom_or_device_lost and maps relay code to inference_failed", () => {
    const err = new Error(
      "The WebGPU device was lost while loading the model. This issue often occurs due to running out of memory (OOM)."
    );
    err.name = "DeviceLostError";
    expect(classifyWebGpuError(err)).toBe("oom_or_device_lost");
    expect(mapWebGpuRelayErrorCode(err)).toBe("inference_failed");
  });

  it("maps QuotaExceededError to storage_quota / inference_failed and shader-f16 to webgpu_unsupported", () => {
    const quotaErr = new Error("Storage quota exceeded");
    quotaErr.name = "QuotaExceededError";
    expect(classifyWebGpuError(quotaErr)).toBe("storage_quota");
    expect(mapWebGpuRelayErrorCode(quotaErr)).toBe("inference_failed");

    const f16Err = new Error("Required feature shader-f16 is missing on this adapter.");
    expect(classifyWebGpuError(f16Err)).toBe("shader_unsupported");
    expect(mapWebGpuRelayErrorCode(f16Err)).toBe("webgpu_unsupported");

    const tokenizerErr = new Error("Cannot handle tokenizer files");
    tokenizerErr.name = "UnsupportedTokenizerFilesError";
    expect(classifyWebGpuError(tokenizerErr)).toBe("unknown");
    expect(mapWebGpuRelayErrorCode(tokenizerErr)).toBe("inference_failed");

    const loraErr = new Error("LoRA adapter weights mismatch");
    expect(classifyWebGpuError(loraErr)).toBe("unknown");
    expect(mapWebGpuRelayErrorCode(loraErr)).toBe("inference_failed");
  });

  it("recommends stepped fallback models down to null at 1.7B", () => {
    expect(recommendFallbackModel(HIGH_UPGRADE_WEBGPU_MODEL)).toBe(DEFAULT_WEBGPU_MODEL);
    expect(recommendFallbackModel(MID_UPGRADE_WEBGPU_MODEL)).toBe(DEFAULT_WEBGPU_MODEL);
    expect(recommendFallbackModel(DEFAULT_WEBGPU_MODEL)).toBe(LOW_TIER_WEBGPU_MODEL);
    expect(recommendFallbackModel(LOW_TIER_WEBGPU_MODEL)).toBeNull();
  });
});

describe("throughput sampling & speed nudges", () => {
  it("ignores < 30 token samples and triggers upgrade/downgrade nudges after >= 2 qualifying samples", () => {
    let samples: WebGpuSpeedSample[] = [];
    samples = recordWebGpuSpeedSample(samples, { completionTokens: 15, evalDurationMs: 250 });
    expect(samples).toHaveLength(0);

    samples = recordWebGpuSpeedSample(samples, { completionTokens: 80, evalDurationMs: 2000 }); // 40 tok/s
    expect(
      evaluateWebGpuSpeedNudge({
        model: DEFAULT_WEBGPU_MODEL,
        samples,
        capabilities: classifyWebGpuCapabilities(makeSignals()),
      })
    ).toBeNull();

    samples = recordWebGpuSpeedSample(samples, { completionTokens: 84, evalDurationMs: 2000 }); // 42 tok/s
    const upgradeNudge = evaluateWebGpuSpeedNudge({
      model: DEFAULT_WEBGPU_MODEL,
      samples,
      capabilities: classifyWebGpuCapabilities(makeSignals()),
    });
    expect(upgradeNudge?.direction).toBe("upgrade");
    expect(upgradeNudge?.targetModel).toBe(HIGH_UPGRADE_WEBGPU_MODEL);
    expect(upgradeNudge?.targetContextSize).toBe(8192);

    let slow: WebGpuSpeedSample[] = [];
    slow = recordWebGpuSpeedSample(slow, { completionTokens: 40, evalDurationMs: 10000 }); // 4 tok/s
    slow = recordWebGpuSpeedSample(slow, { completionTokens: 50, evalDurationMs: 10000 }); // 5 tok/s
    const downgradeNudge = evaluateWebGpuSpeedNudge({
      model: HIGH_UPGRADE_WEBGPU_MODEL,
      samples: slow,
      capabilities: classifyWebGpuCapabilities(makeSignals()),
    });
    expect(downgradeNudge?.direction).toBe("downgrade");
    expect(downgradeNudge?.targetModel).toBe(DEFAULT_WEBGPU_MODEL);
    expect(downgradeNudge?.targetContextSize).toBe(4096);
  });
});
