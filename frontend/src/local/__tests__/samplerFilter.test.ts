import { afterEach, describe, expect, it, vi } from "vitest";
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
});
