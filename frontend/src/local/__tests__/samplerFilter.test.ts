import { afterEach, describe, expect, it, vi } from "vitest";
import { runBrowserOllamaChat } from "../ollamaDriver";
import { runRemoteProviderChat } from "../remoteProviderDriver";
import {
  extractSupportedParameters,
  filterOllamaSamplers,
  filterOpenAiSamplers,
  filterWebGpuSamplers,
  stripNextSamplerTier,
} from "../samplerFilter";

describe("samplerFilter", () => {
  it("extracts supported_parameters cleanly", () => {
    expect(
      extractSupportedParameters({ supported_parameters: ["temperature", " min_p ", 42, ""] })
    ).toEqual(["temperature", "min_p"]);
    expect(extractSupportedParameters({})).toBeUndefined();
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
});
