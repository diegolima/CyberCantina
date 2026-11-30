import { describe, expect, it, vi } from "vitest";
import { WebGpuDriver, deriveWebGpuEvalDurationMs } from "../webgpuDriver";
import { DEFAULT_WEBGPU_MODEL } from "../webgpuCatalog";
import { HIGH_UPGRADE_WEBGPU_MODEL, LOW_TIER_WEBGPU_MODEL, classifyWebGpuCapabilities } from "../webgpuCapabilities";
import { WebGpuFailureRecovery, WebGpuSpeedMetrics } from "../types";

const GIB = 1024 * 1024 * 1024;

function makeSupportedCheck() {
  const capabilities = classifyWebGpuCapabilities({
    apiPresent: true,
    adapterFound: true,
    hasShaderF16: true,
    isFallbackAdapter: false,
    maxBufferSize: 2 * GIB,
    maxStorageBufferBindingSize: 1 * GIB,
    adapterInfo: { vendor: "nvidia", architecture: "", device: "", description: "" },
    deviceMemoryGb: 8,
    isMobile: false,
    storageQuotaBytes: 20 * GIB,
    storageUsageBytes: 0,
    storageAvailableBytes: 20 * GIB,
  });
  return { supported: true, capabilities };
}

describe("deriveWebGpuEvalDurationMs", () => {
  it("prefers usage.extra.decode_tokens_per_s over prefill-contaminated wall clock timing", () => {
    // 60 tokens decoded at 20 tok/s => 3000 ms, even though prefill + decode wall clock was 18000 ms
    const ms = deriveWebGpuEvalDurationMs({
      completionTokens: 60,
      decodeTokensPerSec: 20,
      firstTokenMs: 12000,
      genStartMs: 0,
      endMs: 18000,
    });
    expect(ms).toBe(3000);
  });

  it("falls back to firstTokenMs -> endMs and finally genStartMs -> endMs", () => {
    expect(
      deriveWebGpuEvalDurationMs({
        completionTokens: 60,
        decodeTokensPerSec: null,
        firstTokenMs: 10000,
        genStartMs: 0,
        endMs: 12500,
      })
    ).toBe(2500);

    expect(
      deriveWebGpuEvalDurationMs({
        completionTokens: null,
        decodeTokensPerSec: null,
        firstTokenMs: null,
        genStartMs: 1000,
        endMs: 2400,
      })
    ).toBe(1400);
  });
});

describe("WebGpuDriver telemetry & OOM recovery", () => {
  it("excludes ensureEngine() cold-load time and uses decode_tokens_per_s in streaming mode", async () => {
    let clockMs = 0;
    const worker = { terminate: vi.fn() } as unknown as Worker;
    const metricsSeen: WebGpuSpeedMetrics[] = [];

    const driver = new WebGpuDriver({
      checkAdapter: async () => makeSupportedCheck(),
      createWorker: () => worker,
      now: () => clockMs,
      createEngine: async () => {
        // Simulate 45s cold download + shader compilation
        clockMs += 45000;
        return {
          chat: {
            completions: {
              create: async () => ({
                async *[Symbol.asyncIterator]() {
                  // Simulate 10s prompt prefill before first token
                  clockMs += 10000;
                  yield { choices: [{ delta: { content: "Hello" }, finish_reason: null }] };
                  clockMs += 2000;
                  yield {
                    choices: [{ delta: { content: " world" }, finish_reason: "stop" }],
                    usage: {
                      prompt_tokens: 3000,
                      completion_tokens: 80,
                      extra: { decode_tokens_per_s: 40 },
                    },
                  };
                },
              }),
            },
          },
          unload: vi.fn(),
          reload: vi.fn(),
          setInitProgressCallback: vi.fn(),
          interruptGenerate: vi.fn(),
        } as any;
      },
    });

    driver.subscribe({
      onSpeedMetrics: (m) => metricsSeen.push(m),
    });

    const result = await driver.run(
      {
        type: "llm.request",
        request_id: "r1",
        driver: "webgpu",
        mode: "stream",
        model: DEFAULT_WEBGPU_MODEL,
        messages: [{ role: "user", content: "Hi" }],
        options: { temperature: 0.7, max_tokens: 256, context_size: 4096 },
      },
      () => {}
    );

    expect(result.content).toBe("Hello world");
    expect(result.prompt_tokens).toBe(3000);
    expect(result.completion_tokens).toBe(80);
    // 80 tokens / 40 tok/s = 2000 ms (excludes 45s load & 10s prefill)
    expect(result.eval_duration_ms).toBe(2000);
    expect(metricsSeen).toHaveLength(1);
    expect(metricsSeen[0].tokensPerSec).toBeCloseTo(40, 1);
  });

  it("terminates worker, clears loadedModel, and emits onFailureRecovery on mid-stream DeviceLostError", async () => {
    const terminateA = vi.fn();
    const terminateB = vi.fn();
    let workerCreates = 0;
    const recoveries: WebGpuFailureRecovery[] = [];
    const loadedChanges: Array<string | null> = [];

    const driver = new WebGpuDriver({
      checkAdapter: async () => makeSupportedCheck(),
      createWorker: () => {
        workerCreates += 1;
        return { terminate: workerCreates === 1 ? terminateA : terminateB } as unknown as Worker;
      },
      createEngine: async () =>
        ({
          chat: {
            completions: {
              create: async () => ({
                async *[Symbol.asyncIterator]() {
                  yield { choices: [{ delta: { content: "Partial..." }, finish_reason: null }] };
                  const err = new Error(
                    "The WebGPU device was lost while loading the model. This issue often occurs due to running out of memory (OOM)."
                  );
                  err.name = "DeviceLostError";
                  throw err;
                },
              }),
            },
          },
          unload: vi.fn(),
          reload: vi.fn(),
          setInitProgressCallback: vi.fn(),
          interruptGenerate: vi.fn(),
        }) as any,
    });

    driver.subscribe({
      onFailureRecovery: (r) => recoveries.push(r),
      onLoadedModelChange: (m) => loadedChanges.push(m),
    });

    await expect(
      driver.run(
        {
          type: "llm.request",
          request_id: "r2",
          driver: "webgpu",
          mode: "stream",
          model: HIGH_UPGRADE_WEBGPU_MODEL,
          messages: [{ role: "user", content: "Go" }],
          options: { temperature: 0.7, max_tokens: 256, context_size: 8192 },
        },
        () => {}
      )
    ).rejects.toThrow("WebGPU device was lost");

    expect(terminateA).toHaveBeenCalledTimes(1);
    expect(driver.getLoadedModel()).toBeNull();
    expect(loadedChanges.at(-1)).toBeNull();
    expect(recoveries).toHaveLength(1);
    expect(recoveries[0]).toMatchObject({
      model: HIGH_UPGRADE_WEBGPU_MODEL,
      kind: "oom_or_device_lost",
      fallbackModel: DEFAULT_WEBGPU_MODEL,
    });

    // Next preload creates a fresh worker rather than reusing the terminated one.
    await driver.preload(LOW_TIER_WEBGPU_MODEL, 4096);
    expect(workerCreates).toBe(2);
    expect(driver.getLoadedModel()).toBe(LOW_TIER_WEBGPU_MODEL);
  });

  it("skips onSpeedMetrics for json_mode calls and non-streaming calls lacking decode_tokens_per_s while still returning telemetry", async () => {
    let clockMs = 100;
    const metricsSeen: WebGpuSpeedMetrics[] = [];
    const driver = new WebGpuDriver({
      checkAdapter: async () => makeSupportedCheck(),
      createWorker: () => ({ terminate: vi.fn() }) as unknown as Worker,
      now: () => clockMs,
      createEngine: async () =>
        ({
          chat: {
            completions: {
              create: async () => {
                clockMs += 5000;
                return {
                  choices: [{ message: { content: "{\"ok\":true}" }, finish_reason: "stop" }],
                  usage: { prompt_tokens: 1500, completion_tokens: 45 },
                };
              },
            },
          },
          unload: vi.fn(),
          reload: vi.fn(),
          setInitProgressCallback: vi.fn(),
          interruptGenerate: vi.fn(),
        }) as any,
    });

    driver.subscribe({ onSpeedMetrics: (m) => metricsSeen.push(m) });

    const jsonRes = await driver.run(
      {
        type: "llm.request",
        request_id: "r_json",
        driver: "webgpu",
        mode: "complete",
        model: DEFAULT_WEBGPU_MODEL,
        messages: [{ role: "user", content: "Return JSON" }],
        options: { temperature: 0.2, max_tokens: 256, context_size: 4096, json_mode: true },
      },
      () => {}
    );
    expect(jsonRes.completion_tokens).toBe(45);
    expect(jsonRes.eval_duration_ms).toBe(5000);
    expect(metricsSeen).toHaveLength(0);

    const noDecodeRes = await driver.run(
      {
        type: "llm.request",
        request_id: "r_plain",
        driver: "webgpu",
        mode: "complete",
        model: HIGH_UPGRADE_WEBGPU_MODEL,
        messages: [{ role: "user", content: "Hello" }],
        options: { temperature: 0.7, max_tokens: 256, context_size: 8192 },
      },
      () => {}
    );
    expect(noDecodeRes.eval_duration_ms).toBe(5000);
    expect(metricsSeen).toHaveLength(0);
  });
});
