import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearRemoteCapabilityCache,
  createRemoteCapabilityCache,
  getCachedRemoteCapabilities,
  isNonSamplerBadRequestError,
} from "../remoteCapabilityCache";
import { runBrowserOllamaChat } from "../ollamaDriver";
import { runRemoteProviderChat } from "../remoteProviderDriver";
import { WebGpuDriver } from "../webgpuDriver";
import {
  extractSupportedParameters,
  filterOllamaSamplers,
  filterOpenAiSamplers,
  filterWebGpuSamplers,
  parseAiHordeModels,
  parseOpenRouterModels,
  stripNextSamplerTier,
} from "../samplerFilter";

describe("samplerFilter", () => {
  it("extracts supported_parameters cleanly and parses OpenRouter / AI Horde models", () => {
    expect(
      extractSupportedParameters({ supported_parameters: ["temperature", " min_p ", 42, ""] })
    ).toEqual(["temperature", "min_p"]);
    expect(extractSupportedParameters({})).toBeUndefined();

    const orModels = parseOpenRouterModels(
      {
        data: [
          {
            id: "anthropic/claude-3.7-sonnet",
            context_length: 200000,
            architecture: { modality: "text->text" },
            supported_parameters: ["temperature", "top_p", "top_k"],
          },
        ],
      },
      () => false
    );
    expect(orModels[0].supported_parameters).toEqual(["temperature", "top_p", "top_k"]);

    const hordeModels = parseAiHordeModels(
      [
        {
          id: "koboldcpp/L3-8B",
          workers: 2,
          supported_parameters: ["min_p", "dry_multiplier"],
        },
      ],
      () => false
    );
    expect(hordeModels[0].supported_parameters).toEqual(["min_p", "dry_multiplier"]);
  });

  it("applies dependent-parameter gating and driver wire mapping", () => {
    const raw = {
      top_p: 0.9,
      min_p: 0.05,
      repeat_penalty: 1.0,
      repeat_last_n: 128,
      dry_multiplier: 0,
      dry_base: 1.75,
      xtc_probability: 0.1,
      xtc_threshold: 0.15,
    };

    expect(filterOllamaSamplers(raw)).toEqual({
      top_p: 0.9,
      min_p: 0.05,
      repeat_penalty: 1.0,
    });

    expect(
      filterOpenAiSamplers(
        { ...raw, repeat_penalty: 1.05, dry_multiplier: 0.8 },
        "openai_compat",
        "mistral-nemo"
      )
    ).toEqual({
      top_p: 0.9,
      min_p: 0.05,
      repetition_penalty: 1.05,
      repeat_last_n: 128,
      dry_multiplier: 0.8,
      dry_base: 1.75,
      xtc_probability: 0.1,
      xtc_threshold: 0.15,
    });

    // Claude guard removes top_p.
    expect(
      filterOpenAiSamplers(
        { top_p: 0.85, frequency_penalty: 0.1, repeat_penalty: 1.03 },
        "openrouter",
        "anthropic/claude-3.7-sonnet"
      )
    ).toEqual({
      frequency_penalty: 0.1,
      repetition_penalty: 1.03,
    });

    // WebGPU keeps only MLC-supported fields.
    expect(
      filterWebGpuSamplers({
        top_p: 0.9,
        min_p: 0.05,
        frequency_penalty: 0.1,
        repeat_penalty: 1.05,
        dry_multiplier: 0.5,
      })
    ).toEqual({
      top_p: 0.9,
      frequency_penalty: 0.1,
      repetition_penalty: 1.05,
    });
  });

  it("strips sampler tiers progressively without touching temperature/max_tokens", () => {
    const initial: Record<string, unknown> = {
      model: "x",
      temperature: 0.75,
      max_tokens: 1024,
      dry_multiplier: 0.8,
      dry_base: 1.75,
      xtc_probability: 0.1,
      min_p: 0.06,
      repetition_penalty: 1.06,
      frequency_penalty: 0.2,
    };
    const afterTier1 = stripNextSamplerTier(initial);
    expect(afterTier1).not.toBeNull();
    expect(afterTier1).not.toHaveProperty("dry_multiplier");
    expect(afterTier1).not.toHaveProperty("xtc_probability");
    expect(afterTier1).toHaveProperty("min_p", 0.06);

    const afterTier2 = stripNextSamplerTier(afterTier1!);
    expect(afterTier2).not.toHaveProperty("min_p");
    expect(afterTier2).not.toHaveProperty("repetition_penalty");
    expect(afterTier2).toHaveProperty("frequency_penalty", 0.2);

    const afterTier3 = stripNextSamplerTier(afterTier2!);
    expect(afterTier3).toEqual({
      model: "x",
      temperature: 0.75,
      max_tokens: 1024,
    });
    expect(stripNextSamplerTier(afterTier3!)).toBeNull();
  });
});

describe("browser drivers sampler integration", () => {
  beforeEach(() => {
    clearRemoteCapabilityCache();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("forwards Ollama-allowed samplers into browser Ollama /api/chat options", async () => {
    const seenPayloads: Record<string, any>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        seenPayloads.push(JSON.parse(String(init.body)));
        return new Response(
          JSON.stringify({ message: { content: "ok" }, done: true, done_reason: "stop" }),
          { status: 200 }
        );
      })
    );

    await runBrowserOllamaChat(
      {
        type: "llm.request",
        request_id: "r1",
        driver: "browser_ollama",
        mode: "complete",
        base_url: "http://localhost:11434",
        model: "llama3.1:8b",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: {
            min_p: 0.05,
            repeat_penalty: 1.05,
            repeat_last_n: 128,
            dry_multiplier: 0.5,
          },
        },
      },
      () => {}
    );

    expect(seenPayloads[0].options).toMatchObject({
      temperature: 0.75,
      num_predict: 256,
      min_p: 0.05,
      repeat_penalty: 1.05,
      repeat_last_n: 128,
    });
    expect(seenPayloads[0].options).not.toHaveProperty("dry_multiplier");
  });

  it("retries remote OpenAI-compat on HTTP 422 and 400 across sampler tiers", async () => {
    const seenPayloads: Record<string, any>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        seenPayloads.push(body);
        if ("dry_multiplier" in body) {
          return new Response(JSON.stringify({ detail: "Extra inputs not permitted" }), {
            status: 422,
          });
        }
        if ("min_p" in body) {
          return new Response(JSON.stringify({ error: "Unsupported min_p" }), { status: 400 });
        }
        return new Response(
          JSON.stringify({
            choices: [{ message: { content: "ok" }, finish_reason: "stop" }],
          }),
          { status: 200 }
        );
      })
    );

    const res = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r2",
        driver: "openai_compat",
        mode: "complete",
        base_url: "https://api.example.com/v1",
        model: "gpt-custom",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: {
            min_p: 0.06,
            frequency_penalty: 0.2,
            repeat_penalty: 1.06,
            dry_multiplier: 0.8,
            dry_base: 1.75,
          },
        },
      },
      "sk-test",
      () => {}
    );

    expect(res.content).toBe("ok");
    expect(seenPayloads).toHaveLength(3);
    expect(seenPayloads[0]).toHaveProperty("dry_multiplier", 0.8);
    expect(seenPayloads[1]).not.toHaveProperty("dry_multiplier");
    expect(seenPayloads[1]).toHaveProperty("min_p", 0.06);
    expect(seenPayloads[2]).not.toHaveProperty("min_p");
    expect(seenPayloads[2]).toHaveProperty("frequency_penalty", 0.2);
  });

  it("handles remote Ollama native branch, /v1 fallback, streaming 3-tier 422/400, and WebGpuDriver", async () => {
    const urlsAndBodies: Array<{ url: string; body: Record<string, any> }> = [];
    let allowNative = true;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        urlsAndBodies.push({ url, body });
        if (url.endsWith("/api/chat")) {
          if (allowNative) {
            return new Response(
              JSON.stringify({ message: { content: "native ok" }, done: true, done_reason: "stop" }),
              { status: 200 }
            );
          }
          return new Response("native unsupported", { status: 500 });
        }
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "oai ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );

    const nativeRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r3",
        driver: "ollama",
        mode: "complete",
        base_url: "http://localhost:11434",
        model: "qwen2.5:14b",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: { repeat_penalty: 1.05, dry_multiplier: 0.6 },
        },
      },
      null,
      () => {}
    );
    expect(nativeRes.content).toBe("native ok");
    expect(urlsAndBodies[0].body.options).toHaveProperty("repeat_penalty", 1.05);
    expect(urlsAndBodies[0].body.options).not.toHaveProperty("dry_multiplier");

    urlsAndBodies.length = 0;
    allowNative = false;
    const fallbackRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r4",
        driver: "ollama",
        mode: "complete",
        base_url: "http://localhost:11434",
        model: "qwen2.5:14b",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: { repeat_penalty: 1.05, dry_multiplier: 0.6 },
        },
      },
      null,
      () => {}
    );
    expect(fallbackRes.content).toBe("oai ok");
    expect(urlsAndBodies[1].url).toContain("/v1/chat/completions");
    expect(urlsAndBodies[1].body).toHaveProperty("repetition_penalty", 1.05);
    expect(urlsAndBodies[1].body).toHaveProperty("dry_multiplier", 0.6);

    // Streaming opaque 422 / 400 across all 3 tiers + stream_options
    const streamPayloads: Record<string, any>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        streamPayloads.push(body);
        if ("stream_options" in body) {
          return new Response(JSON.stringify({ error: "stream_options unsupported" }), { status: 400 });
        }
        if ("dry_multiplier" in body) {
          return new Response("Opaque validation failure", { status: 422 });
        }
        if ("min_p" in body) {
          return new Response("Opaque error", { status: 400 });
        }
        if ("frequency_penalty" in body) {
          return new Response("Still rejected", { status: 422 });
        }
        const sse = [
          'data: {"choices":[{"delta":{"content":"streamed ok"}}]}\n\n',
          'data: {"choices":[{"finish_reason":"stop"}]}\n\n',
          "data: [DONE]\n\n",
        ].join("");
        return new Response(sse, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      })
    );
    const streamChunks: string[] = [];
    const streamRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r5",
        driver: "openai_compat",
        mode: "stream",
        base_url: "https://api.example.com/v1",
        model: "gpt-custom",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: {
            top_p: 0.9,
            min_p: 0.05,
            frequency_penalty: 0.2,
            repeat_penalty: 1.05,
            dry_multiplier: 0.8,
          },
        },
      },
      "sk-test",
      (d) => streamChunks.push(d)
    );
    expect(streamRes.content).toBe("streamed ok");
    expect(streamChunks).toEqual(["streamed ok"]);
    expect(streamPayloads).toHaveLength(5);
    expect(streamPayloads[4]).toHaveProperty("temperature", 0.75);
    expect(streamPayloads[4]).toHaveProperty("max_tokens", 256);

    // WebGpuDriver filters samplers via filterWebGpuSamplers
    const seenWebGpuCalls: Record<string, any>[] = [];
    const fakeEngine = {
      setInitProgressCallback: () => {},
      reload: async () => {},
      unload: async () => {},
      interruptGenerate: () => {},
      chat: {
        completions: {
          create: async (opts: Record<string, any>) => {
            seenWebGpuCalls.push(opts);
            return {
              choices: [{ message: { content: "webgpu ok" }, finish_reason: "stop" }],
              usage: { prompt_tokens: 4, completion_tokens: 2 },
            };
          },
        },
      },
    };
    const driver = new WebGpuDriver({
      checkAdapter: async () => ({ supported: true, adapterInfo: "fake" } as any),
      createWorker: () => ({ terminate: () => {} }) as unknown as Worker,
      createEngine: async () => fakeEngine as any,
      now: () => 100,
    });
    const wgRes = await driver.run(
      {
        type: "llm.request",
        request_id: "r6",
        driver: "webgpu",
        mode: "complete",
        base_url: "",
        model: "Llama-3.2-3B-Instruct-q4f16_1-MLC",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 128,
          samplers: {
            top_p: 0.9,
            min_p: 0.05,
            frequency_penalty: 0.1,
            repeat_penalty: 1.04,
            dry_multiplier: 0.6,
          },
        },
      },
      () => {}
    );
    expect(wgRes.content).toBe("webgpu ok");
    expect(seenWebGpuCalls[0]).toMatchObject({
      top_p: 0.9,
      frequency_penalty: 0.1,
      repetition_penalty: 1.04,
    });
    expect(seenWebGpuCalls[0]).not.toHaveProperty("min_p");
    expect(seenWebGpuCalls[0]).not.toHaveProperty("dry_multiplier");
  });

  it("caches stripped sampler tiers across turns, supports sparse Tier-1 presets, and enforces fail-fast markers safely", async () => {
    // 1. Sparse Tier-1-only preset (`min_p` only, no Tier 0 keys) caches across Turn 1 -> Turn 2.
    let callCount = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        callCount += 1;
        const body = JSON.parse(String(init.body));
        if ("min_p" in body) {
          return new Response(JSON.stringify({ error: "min_p unsupported" }), { status: 400 });
        }
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );
    const reqSparse = {
      type: "llm.request" as const,
      request_id: "r-sparse-1",
      driver: "openai_compat" as const,
      provider_id: "prov_sparse",
      mode: "complete" as const,
      base_url: "https://api.example.com/v1",
      model: "sparse-model",
      messages: [{ role: "user", content: "hi" }],
      options: {
        temperature: 0.75,
        max_tokens: 256,
        samplers: { min_p: 0.05, top_p: 0.9 },
      },
    };
    await runRemoteProviderChat(reqSparse, "sk-test", () => {});
    expect(callCount).toBe(2);

    callCount = 0;
    await runRemoteProviderChat({ ...reqSparse, request_id: "r-sparse-2" }, "sk-test", () => {});
    expect(callCount).toBe(1);

    // 1b. Streaming mode (`mode: "stream"`) caches stripped sampler tiers and skips 400s on Turn 2.
    const streamCacheFetch = vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      if ("dry_multiplier" in body) {
        return new Response(JSON.stringify({ error: "dry_multiplier unsupported" }), { status: 400 });
      }
      return new Response(
        [
          'data: {"choices":[{"delta":{"content":"stream cache ok"}}]}\n\n',
          'data: {"choices":[{"finish_reason":"stop"}]}\n\n',
          "data: [DONE]\n\n",
        ].join(""),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });
    vi.stubGlobal("fetch", streamCacheFetch);
    const reqStreamCache = {
      type: "llm.request" as const,
      request_id: "r-stream-cache-1",
      driver: "openai_compat" as const,
      provider_id: "prov_stream_cache",
      mode: "stream" as const,
      base_url: "https://api.example.com/v1",
      model: "stream-cache-model",
      messages: [{ role: "user", content: "hi" }],
      options: {
        temperature: 0.75,
        max_tokens: 256,
        samplers: { dry_multiplier: 0.8, top_p: 0.9 },
      },
    };
    const streamRes1 = await runRemoteProviderChat(reqStreamCache, "sk-test", () => {});
    expect(streamRes1.content).toBe("stream cache ok");
    expect(streamCacheFetch).toHaveBeenCalledTimes(2);

    streamCacheFetch.mockClear();
    const streamRes2 = await runRemoteProviderChat(
      { ...reqStreamCache, request_id: "r-stream-cache-2" },
      "sk-test",
      () => {}
    );
    expect(streamRes2.content).toBe("stream cache ok");
    expect(streamCacheFetch).toHaveBeenCalledTimes(1);

    // 2. Fatal non-sampler 400 markers terminate in 1 request; "Parameter 'dry_multiplier' does not exist" still retries!
    for (const markerMsg of [
      "context_length_exceeded",
      "context length exceeded",
      "insufficient_quota",
      "invalid_api_key",
      "model_not_found",
      "The model foo does not exist",
    ]) {
      expect(isNonSamplerBadRequestError(markerMsg.toLowerCase())).toBe(true);
      const failFastFetch = vi.fn().mockResolvedValueOnce(
        new Response(JSON.stringify({ error: markerMsg }), { status: 400 })
      );
      vi.stubGlobal("fetch", failFastFetch);
      await expect(
        runRemoteProviderChat(
          {
            ...reqSparse,
            request_id: "r-ff",
            model: "fresh-ff-model",
            options: {
              temperature: 0.75,
              max_tokens: 256,
              samplers: { dry_multiplier: 0.8, min_p: 0.05, top_p: 0.9 },
            },
          },
          "sk-test",
          () => {}
        )
      ).rejects.toMatchObject({ code: "inference_failed" });
      expect(failFastFetch).toHaveBeenCalledTimes(1);
    }

    expect(isNonSamplerBadRequestError("parameter 'dry_multiplier' does not exist")).toBe(false);
    const proxyFetch = vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      if ("dry_multiplier" in body) {
        return new Response(
          JSON.stringify({ error: "Parameter 'dry_multiplier' does not exist" }),
          { status: 400 }
        );
      }
      return new Response(
        JSON.stringify({ choices: [{ message: { content: "proxy ok" }, finish_reason: "stop" }] }),
        { status: 200 }
      );
    });
    vi.stubGlobal("fetch", proxyFetch);
    const proxyRes = await runRemoteProviderChat(
      {
        ...reqSparse,
        request_id: "r-proxy",
        model: "proxy-model",
        options: {
          temperature: 0.75,
          max_tokens: 256,
          samplers: { dry_multiplier: 0.8, top_p: 0.9 },
        },
      },
      "sk-test",
      () => {}
    );
    expect(proxyRes.content).toBe("proxy ok");
    expect(proxyFetch).toHaveBeenCalledTimes(2);

    // 3. Unit tests for LRU eviction, 30-min TTL expiry, and cross-call monotonic merge.
    let nowMs = 1_000;
    const localCache = createRemoteCapabilityCache({
      maxEntries: 2,
      ttlMs: 1_800_000,
      now: () => nowMs,
    });
    localCache.recordDowngrade({
      providerScope: "p1",
      rootUrl: "https://api.example.com/v1/",
      model: "m1",
      initialPayload: { min_p: 0.05 },
      finalPayload: {},
      disableReasoning: false,
    });
    localCache.recordDowngrade({
      providerScope: "p1",
      rootUrl: "https://api.example.com/v1",
      model: "m2",
      initialPayload: { min_p: 0.05 },
      finalPayload: {},
      disableReasoning: false,
    });
    localCache.recordDowngrade({
      providerScope: "p1",
      rootUrl: "https://api.example.com/v1",
      model: "m3",
      initialPayload: { min_p: 0.05 },
      finalPayload: {},
      disableReasoning: false,
    });
    expect(localCache.get({ providerScope: "p1", rootUrl: "https://api.example.com/v1", model: "m1" })).toBeNull();
    // Cross-call monotonic merge preserves both reasoning and samplers on m2.
    localCache.recordDowngrade({
      providerScope: "p1",
      rootUrl: "https://api.example.com/v1",
      model: "m2",
      initialPayload: { reasoning: { effort: "none" } },
      finalPayload: { reasoning: { effort: "low", exclude: true } },
      disableReasoning: true,
    });
    const merged = localCache.get({ providerScope: "p1", rootUrl: "https://api.example.com/v1", model: "m2" });
    expect(merged?.strippedSamplerTiers).toBe(2);
    expect(merged?.reasoningMode).toBe("low");
    nowMs += 1_800_000;
    expect(localCache.get({ providerScope: "p1", rootUrl: "https://api.example.com/v1", model: "m2" })).toBeNull();
  });

  it("enforces unwindowed sampler guard across presets, long-form custom, supportedParameters, and Tier-1 cascade", async () => {
    // 1. Named preset on OpenRouter strips frequency_penalty & repetition_penalty even on short turns.
    expect(
      filterOpenAiSamplers(
        {
          min_p: 0.05,
          frequency_penalty: 0.1,
          presence_penalty: 0.1,
          repeat_penalty: 1.03,
        },
        "openrouter",
        "moonshotai/kimi-k3",
        { maxTokens: 1024, samplerPreset: "balanced" }
      )
    ).toEqual({
      min_p: 0.05,
      presence_penalty: 0.1,
    });

    // 2. Short-turn Custom on OpenRouter preserves explicit penalties, while long-form (>1024 or longForm) strips them.
    const customRaw = {
      min_p: 0.05,
      frequency_penalty: 0.15,
      presence_penalty: 0.1,
      repeat_penalty: 1.05,
    };
    expect(
      filterOpenAiSamplers(customRaw, "openrouter", "moonshotai/kimi-k3", {
        maxTokens: 1024,
        samplerPreset: "custom",
      })
    ).toEqual({
      min_p: 0.05,
      frequency_penalty: 0.15,
      presence_penalty: 0.1,
      repetition_penalty: 1.05,
    });
    expect(
      filterOpenAiSamplers(customRaw, "openrouter", "moonshotai/kimi-k3", {
        maxTokens: 4096,
        samplerPreset: "custom",
      })
    ).toEqual({
      min_p: 0.05,
      presence_penalty: 0.1,
    });
    expect(
      filterOpenAiSamplers(customRaw, "openrouter", "moonshotai/kimi-k3", {
        maxTokens: 512,
        longForm: true,
        samplerPreset: "custom",
      })
    ).toEqual({
      min_p: 0.05,
      presence_penalty: 0.1,
    });

    // 3. WebGPU matches cloud preset & long-form guard.
    expect(
      filterWebGpuSamplers(
        { top_p: 0.9, frequency_penalty: 0.1, presence_penalty: 0.1, repeat_penalty: 1.03 },
        { maxTokens: 512, samplerPreset: "balanced" }
      )
    ).toEqual({
      top_p: 0.9,
      presence_penalty: 0.1,
    });

    // 4. Generic openai_compat intersects supportedParameters and guards missing repeat_last_n.
    expect(
      filterOpenAiSamplers(
        { min_p: 0.05, frequency_penalty: 0.1, presence_penalty: 0.1, repeat_penalty: 1.03, repeat_last_n: 128 },
        "openai_compat",
        "vllm-model",
        {
          maxTokens: 1024,
          samplerPreset: "balanced",
          supportedParameters: ["min_p", "presence_penalty", "frequency_penalty", "repetition_penalty"],
        }
      )
    ).toEqual({
      min_p: 0.05,
      presence_penalty: 0.1,
    });

    // 5. Tier-1 cascade drops frequency_penalty & repetition_penalty on long-form without inflating strippedSamplerTiers.
    const cache = createRemoteCapabilityCache();
    const initial = {
      model: "strict-oai",
      max_tokens: 512,
      dry_multiplier: 0.5,
      repeat_last_n: 128,
      min_p: 0.05,
      repetition_penalty: 1.03,
      frequency_penalty: 0.1,
      presence_penalty: 0.1,
    };
    const afterTier1 = stripNextSamplerTier(initial, { longForm: true });
    expect(afterTier1).toEqual({
      model: "strict-oai",
      max_tokens: 512,
      min_p: 0.05,
      presence_penalty: 0.1,
    });
    cache.recordDowngrade({
      providerScope: "p-strict",
      rootUrl: "https://api.example.com/v1",
      model: "strict-oai",
      initialPayload: initial,
      finalPayload: afterTier1!,
      disableReasoning: false,
      longForm: true,
    });
    expect(
      cache.get({ providerScope: "p-strict", rootUrl: "https://api.example.com/v1", model: "strict-oai" })
        ?.strippedSamplerTiers
    ).toBe(1);
    const reapplied = cache.applyToPayload(initial, {
      providerScope: "p-strict",
      rootUrl: "https://api.example.com/v1",
      model: "strict-oai",
      disableReasoning: false,
      longForm: true,
    });
    expect(reapplied).toEqual({
      model: "strict-oai",
      max_tokens: 512,
      min_p: 0.05,
      presence_penalty: 0.1,
    });

    // 6. runRemoteProviderChat driver integration: Tier-1 long-form HTTP 400 cascades without inflating cache tier + OpenRouter named preset + WebGPU long-form/preset guard.
    clearRemoteCapabilityCache();
    const compatPayloads: Record<string, any>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        compatPayloads.push(body);
        if ("dry_multiplier" in body) {
          return new Response(JSON.stringify({ error: "Unsupported: dry_multiplier" }), { status: 400 });
        }
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "compat ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );
    const compatReq = {
      type: "llm.request" as const,
      request_id: "r-compat-tier1",
      driver: "openai_compat" as const,
      provider_id: "p-compat-strict",
      mode: "complete" as const,
      base_url: "https://api.example.com/v1",
      model: "strict-oai-driver",
      messages: [{ role: "user", content: "chapter" }],
      options: {
        temperature: 0.75,
        max_tokens: 512,
        long_form: true,
        samplers: {
          dry_multiplier: 0.5,
          repeat_last_n: 128,
          min_p: 0.05,
          repetition_penalty: 1.03,
          frequency_penalty: 0.1,
          presence_penalty: 0.1,
        },
      },
    };
    const compatRes1 = await runRemoteProviderChat(compatReq, "sk-test", () => {});
    expect(compatRes1.content).toBe("compat ok");
    expect(compatPayloads).toHaveLength(2);
    expect(compatPayloads[1]).not.toHaveProperty("dry_multiplier");
    expect(compatPayloads[1]).not.toHaveProperty("repeat_last_n");
    expect(compatPayloads[1]).not.toHaveProperty("frequency_penalty");
    expect(compatPayloads[1]).not.toHaveProperty("repetition_penalty");
    expect(compatPayloads[1]).toMatchObject({ min_p: 0.05, presence_penalty: 0.1 });
    expect(
      getCachedRemoteCapabilities({
        providerScope: "p-compat-strict",
        rootUrl: "https://api.example.com/v1",
        model: "strict-oai-driver",
      })?.strippedSamplerTiers
    ).toBe(1);

    const compatRes2 = await runRemoteProviderChat(
      { ...compatReq, request_id: "r-compat-tier1-turn2" },
      "sk-test",
      () => {}
    );
    expect(compatRes2.content).toBe("compat ok");
    expect(compatPayloads).toHaveLength(3);
    expect(compatPayloads[2]).not.toHaveProperty("frequency_penalty");
    expect(compatPayloads[2]).not.toHaveProperty("repetition_penalty");
    expect(compatPayloads[2]).toMatchObject({ min_p: 0.05, presence_penalty: 0.1 });

    // OpenRouter named preset omits unwindowed penalties even on short turns.
    const orPayloads: Record<string, any>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        orPayloads.push(body);
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "or preset ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );
    const orPresetRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or-preset",
        driver: "openrouter",
        provider_id: "p-or-preset",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "moonshotai/kimi-k3",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 256,
          sampler_preset: "balanced",
          samplers: {
            top_p: 0.94,
            min_p: 0.05,
            frequency_penalty: 0.1,
            presence_penalty: 0.1,
            repeat_penalty: 1.03,
            repeat_last_n: 128,
          },
        },
      },
      "sk-or",
      () => {}
    );
    expect(orPresetRes.content).toBe("or preset ok");
    expect(orPayloads).toHaveLength(1);
    expect(orPayloads[0]).not.toHaveProperty("frequency_penalty");
    expect(orPayloads[0]).not.toHaveProperty("repetition_penalty");
    expect(orPayloads[0]).not.toHaveProperty("repeat_last_n");
    expect(orPayloads[0]).toMatchObject({ top_p: 0.94, min_p: 0.05, presence_penalty: 0.1 });

    // WebGpuDriver guards balanced named preset (short turn) and long_form Custom, while preserving short Custom.
    const webGpuCalls: Record<string, any>[] = [];
    const fakeWebGpuEngine = {
      setInitProgressCallback: () => {},
      reload: async () => {},
      unload: async () => {},
      interruptGenerate: () => {},
      chat: {
        completions: {
          create: async (opts: Record<string, any>) => {
            webGpuCalls.push(opts);
            return {
              choices: [{ message: { content: "wg guarded ok" }, finish_reason: "stop" }],
              usage: { prompt_tokens: 4, completion_tokens: 2 },
            };
          },
        },
      },
    };
    const wgGuardDriver = new WebGpuDriver({
      checkAdapter: async () => ({ supported: true, adapterInfo: "fake" } as any),
      createWorker: () => ({ terminate: () => {} }) as unknown as Worker,
      createEngine: async () => fakeWebGpuEngine as any,
      now: () => 200,
    });

    await wgGuardDriver.run(
      {
        type: "llm.request",
        request_id: "r-wg-balanced",
        driver: "webgpu",
        mode: "complete",
        base_url: "",
        model: "Llama-3.2-3B-Instruct-q4f16_1-MLC",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.75,
          max_tokens: 128,
          sampler_preset: "balanced",
          samplers: {
            top_p: 0.94,
            frequency_penalty: 0.1,
            presence_penalty: 0.1,
            repeat_penalty: 1.03,
          },
        },
      },
      () => {}
    );
    expect(webGpuCalls[0]).toMatchObject({ top_p: 0.94, presence_penalty: 0.1 });
    expect(webGpuCalls[0]).not.toHaveProperty("frequency_penalty");
    expect(webGpuCalls[0]).not.toHaveProperty("repetition_penalty");

    await wgGuardDriver.run(
      {
        type: "llm.request",
        request_id: "r-wg-custom-long",
        driver: "webgpu",
        mode: "complete",
        base_url: "",
        model: "Llama-3.2-3B-Instruct-q4f16_1-MLC",
        messages: [{ role: "user", content: "chapter" }],
        options: {
          temperature: 0.75,
          max_tokens: 512,
          long_form: true,
          sampler_preset: "custom",
          samplers: {
            top_p: 0.9,
            frequency_penalty: 0.15,
            presence_penalty: 0.1,
            repeat_penalty: 1.05,
          },
        },
      },
      () => {}
    );
    expect(webGpuCalls[1]).toMatchObject({ top_p: 0.9, presence_penalty: 0.1 });
    expect(webGpuCalls[1]).not.toHaveProperty("frequency_penalty");
    expect(webGpuCalls[1]).not.toHaveProperty("repetition_penalty");
  });
});
