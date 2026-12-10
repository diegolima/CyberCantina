import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  deleteProviderCredential,
  getProviderCredential,
  hasProviderCredential,
  pruneMissingProviderCredentials,
  setProviderCredential,
} from "../credentialVault";
import {
  clearRemoteCapabilityCache,
  getCachedRemoteCapabilities,
} from "../remoteCapabilityCache";
import {
  extractCacheUsage,
  normalizeRemoteBaseUrl,
  probeRemoteProvider,
  RemoteDriverError,
  runRemoteProviderChat,
} from "../remoteProviderDriver";

function createMemoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear() {
      map.clear();
    },
    getItem(key: string) {
      return map.has(key) ? map.get(key)! : null;
    },
    key(index: number) {
      return Array.from(map.keys())[index] ?? null;
    },
    removeItem(key: string) {
      map.delete(key);
    },
    setItem(key: string, value: string) {
      map.set(key, value);
    },
  };
}

describe("credentialVault", () => {
  beforeEach(() => {
    const storage = createMemoryStorage();
    vi.stubGlobal("window", { localStorage: storage, location: { origin: "https://app.test" } });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("isolates credentials per user and provider", () => {
    setProviderCredential("user_a", "prov_1", "sk-alice");
    setProviderCredential("user_b", "prov_1", "sk-bob");

    expect(getProviderCredential("user_a", "prov_1")).toBe("sk-alice");
    expect(getProviderCredential("user_b", "prov_1")).toBe("sk-bob");
    expect(hasProviderCredential("user_a", "prov_1")).toBe(true);
    expect(hasProviderCredential("user_c", "prov_1")).toBe(false);

    deleteProviderCredential("user_a", "prov_1");
    expect(getProviderCredential("user_a", "prov_1")).toBeNull();
    expect(getProviderCredential("user_b", "prov_1")).toBe("sk-bob");
  });

  it("prunes only deleted providers and preserves keys for existing paused providers", () => {
    setProviderCredential("user_a", "prov_keep", "sk-keep");
    setProviderCredential("user_a", "prov_deleted", "sk-deleted");
    setProviderCredential("user_b", "prov_deleted", "sk-other-user");

    pruneMissingProviderCredentials("user_a", new Set(["prov_keep"]));

    expect(getProviderCredential("user_a", "prov_keep")).toBe("sk-keep");
    expect(getProviderCredential("user_a", "prov_deleted")).toBeNull();
    expect(getProviderCredential("user_b", "prov_deleted")).toBe("sk-other-user");
  });
});

describe("remoteProviderDriver", () => {
  beforeEach(() => {
    clearRemoteCapabilityCache();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("probes OpenRouter via /auth/key and /models with Bearer token", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ data: { label: "ok" } }), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [{ id: "anthropic/claude-sonnet-4", context_length: 200000 }],
          }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", fetchMock);

    const res = await probeRemoteProvider({
      type: "openrouter",
      baseUrl: "https://openrouter.ai/api/v1",
      token: "sk-or-test",
    });

    expect(res.reachable).toBe(true);
    expect(res.protocol).toBe("openai_compat");
    expect(res.chat_models).toEqual(["anthropic/claude-sonnet-4"]);
    expect(fetchMock.mock.calls[0][0]).toBe("https://openrouter.ai/api/v1/auth/key");
    expect(fetchMock.mock.calls[0][1].headers).toEqual({
      Authorization: "Bearer sk-or-test",
    });
  });

  it("refuses silent AI Horde anonymous fallback when browser token is missing", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const probe = await probeRemoteProvider({
      type: "aihorde",
      baseUrl: "https://oai.stablehorde.net/v1",
      token: null,
      requireToken: true,
    });
    expect(probe.reachable).toBe(false);
    expect(probe.error_code).toBe("browser_credential_missing");
    expect(fetchMock).not.toHaveBeenCalled();

    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-horde",
          driver: "aihorde",
          provider_id: "prov_h",
          mode: "complete",
          base_url: "https://oai.stablehorde.net/v1",
          model: "koboldcpp/test",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 64 },
        },
        null,
        () => {}
      )
    ).rejects.toMatchObject({ code: "browser_credential_missing" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("classifies TypeError as cors_or_network_error on remote probe", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const res = await probeRemoteProvider({
      type: "ollama",
      baseUrl: "https://ollama.example.com",
      token: "tok-123",
    });
    expect(res.reachable).toBe(false);
    expect(res.error_code).toBe("cors_or_network_error");
  });

  it("streams OpenRouter SSE deltas directly from browser", async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'));
        controller.enqueue(encoder.encode('data: {"choices":[{"delta":{"content":"browser!"}}]}\n\n'));
        controller.enqueue(encoder.encode("data: [DONE]\n\n"));
        controller.close();
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const chunks: string[] = [];
    const res = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "openai/gpt-4o-mini",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 128, disable_reasoning: true },
      },
      "sk-or-live",
      (d) => chunks.push(d)
    );

    expect(chunks.join("")).toBe("Hello browser!");
    expect(res.content).toBe("Hello browser!");
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer sk-or-live");
  });

  it("selects low+exclude upfront from reasoning_supported_efforts and steps down 400 reasoning retries", async () => {
    const encoder = new TextEncoder();
    const okStream = () =>
      new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('data: {"choices":[{"delta":{"content":"Neon OK"}}]}\n\n'));
          controller.enqueue(encoder.encode("data: [DONE]\n\n"));
          controller.close();
        },
      });

    // 1. Known Gemini 4 Neon efforts -> sends { effort: "low", exclude: true } on first attempt
    const fetchCatalogMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(okStream(), { status: 200 }));
    vi.stubGlobal("fetch", fetchCatalogMock);

    const resCatalog = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or-neon",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "google/gemini-4-neon",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.7,
          max_tokens: 1024,
          disable_reasoning: true,
          reasoning_supported_efforts: ["xhigh", "high", "medium", "low"],
        },
      },
      "sk-or-live",
      () => {}
    );
    expect(resCatalog.content).toBe("Neon OK");
    expect(fetchCatalogMock).toHaveBeenCalledTimes(1);
    const firstBody = JSON.parse(fetchCatalogMock.mock.calls[0][1].body as string);
    expect(firstBody.reasoning).toEqual({ effort: "low", exclude: true });

    // 2. Unknown model steps down none -> minimal+exclude -> low+exclude -> exclude -> omitted
    const fetchStepMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "reasoning effort none unsupported" }), { status: 400 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "reasoning effort minimal unsupported" }), { status: 400 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "reasoning effort low unsupported" }), { status: 400 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "reasoning object unsupported" }), { status: 400 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ choices: [{ message: { content: "Recovered" } }] }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", fetchStepMock);

    const resStep = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or-step",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "custom/reasoning-model",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.7,
          max_tokens: 512,
          disable_reasoning: true,
        },
      },
      "sk-or-live",
      () => {}
    );
    expect(resStep.content).toBe("Recovered");
    expect(fetchStepMock).toHaveBeenCalledTimes(5);
    const payloads = fetchStepMock.mock.calls.map((c) => JSON.parse(c[1].body as string));
    expect(payloads[0].reasoning).toEqual({ effort: "none" });
    expect(payloads[1].reasoning).toEqual({ effort: "minimal", exclude: true });
    expect(payloads[2].reasoning).toEqual({ effort: "low", exclude: true });
    expect(payloads[3].reasoning).toEqual({ exclude: true });
    expect("reasoning" in payloads[4]).toBe(false);

    // 3. Unrelated 400 does NOT strip reasoning; "thinking" phrasing triggers step-down;
    //    compound 400 (stream_options + 4 reasoning steps + cache_control + 3 sampler tiers) fits in retryAttempt < 9
    const fetchUnrelated = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "invalid model id" }), { status: 400 }));
    vi.stubGlobal("fetch", fetchUnrelated);
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-or-unrelated",
          driver: "openrouter",
          provider_id: "prov_or",
          mode: "complete",
          base_url: "https://openrouter.ai/api/v1",
          model: "custom/bad-model",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 512, disable_reasoning: true },
        },
        "sk-or-live",
        () => {}
      )
    ).rejects.toBeInstanceOf(RemoteDriverError);
    expect(fetchUnrelated).toHaveBeenCalledTimes(1);

    const fetchCompound = vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body ?? "{}"));
      if ("stream_options" in body) {
        return new Response(JSON.stringify({ error: "Unsupported parameter: stream_options" }), { status: 400 });
      }
      if ("reasoning" in body) {
        return new Response(JSON.stringify({ error: "Thinking budget cannot be 0" }), { status: 400 });
      }
      if (Array.isArray(body?.messages?.[0]?.content)) {
        return new Response(JSON.stringify({ error: "cache_control must be a string" }), { status: 400 });
      }
      if ("dry_multiplier" in body) {
        return new Response(JSON.stringify({ error: "dry_multiplier unsupported" }), { status: 422 });
      }
      if ("min_p" in body || "repetition_penalty" in body) {
        return new Response(JSON.stringify({ error: "min_p unsupported" }), { status: 400 });
      }
      if ("frequency_penalty" in body) {
        return new Response(JSON.stringify({ error: "frequency_penalty unsupported" }), { status: 422 });
      }
      return new Response(okStream(), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchCompound);
    const resCompound = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or-compound",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "anthropic/claude-sonnet-4",
        messages: [
          { role: "system", content: "Static" },
          { role: "user", content: "hi" },
        ],
        options: {
          temperature: 0.7,
          max_tokens: 512,
          disable_reasoning: true,
          prompt_cache_ttl: "1h",
          cache_breakpoints: [0],
          samplers: {
            dry_multiplier: 0.5,
            dry_base: 1.75,
            dry_allowed_length: 2,
            min_p: 0.05,
            repeat_penalty: 1.05,
            frequency_penalty: 0.1,
          },
        },
      },
      "sk-or-live",
      () => {}
    );
    expect(resCompound.content).toBe("Neon OK");
    expect(fetchCompound).toHaveBeenCalledTimes(9);
  });

  it("throws RemoteDriverError on OpenRouter 401", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("unauthorized", { status: 401 })));
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-401",
          driver: "openrouter",
          provider_id: "prov_or",
          mode: "complete",
          base_url: "https://openrouter.ai/api/v1",
          model: "openai/gpt-4o-mini",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 128 },
        },
        "sk-bad",
        () => {}
      )
    ).rejects.toBeInstanceOf(RemoteDriverError);
  });

  it("probes NanoGPT for reachability without requiring a token and merges embedding models", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ data: [{ id: "openai/gpt-5" }, { id: "deepseek/deepseek-r1:fast" }] }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ data: [{ id: "cohere/embed-5-fast" }] }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", fetchMock);

    const res = await probeRemoteProvider({
      type: "nanogpt",
      baseUrl: "https://nano-gpt.com/api/v1",
      token: null,
    });

    expect(res.reachable).toBe(true);
    expect(res.protocol).toBe("openai_compat");
    expect(res.chat_models).toEqual(["openai/gpt-5", "deepseek/deepseek-r1:fast"]);
    expect(res.embedding_models).toEqual(["cohere/embed-5-fast"]);
    expect(fetchMock.mock.calls[0][0]).toBe("https://nano-gpt.com/api/v1/models");
    expect(fetchMock.mock.calls[1][0]).toBe("https://nano-gpt.com/api/v1/embedding-models");
  });

  it("streams NanoGPT SSE deltas and requires a browser token for chat", async () => {
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-ng-missing",
          driver: "nanogpt",
          provider_id: "prov_ng",
          mode: "complete",
          base_url: "https://nano-gpt.com/api/v1",
          model: "openai/gpt-5",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 64 },
        },
        null,
        () => {}
      )
    ).rejects.toMatchObject({ code: "browser_credential_missing" });

    const encoder = new TextEncoder();
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"choices":[{"delta":{"content":"Nano "}}]}\n\n'));
        controller.enqueue(encoder.encode('data: {"choices":[{"delta":{"content":"GPT"}}]}\n\n'));
        controller.enqueue(encoder.encode("data: [DONE]\n\n"));
        controller.close();
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const chunks: string[] = [];
    const res = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-ng-stream",
        driver: "nanogpt",
        provider_id: "prov_ng",
        mode: "stream",
        base_url: "https://api.nano-gpt.com",
        model: "openai/gpt-5",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 128, disable_reasoning: true },
      },
      "ng-live",
      (d) => chunks.push(d)
    );

    expect(chunks.join("")).toBe("Nano GPT");
    expect(res.content).toBe("Nano GPT");
    expect(fetchMock.mock.calls[0][0]).toBe("https://api.nano-gpt.com/api/v1/chat/completions");
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer ng-live");
  });

  it("probes and streams generic OpenAI-compatible providers with or without an API key", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            data: [
              { id: "gpt-4o-mini" },
              { id: "text-embedding-3-small" },
            ],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          'data: {"choices":[{"delta":{"content":"Generic "}}]}\n\ndata: {"choices":[{"delta":{"content":"OpenAI"}}]}\n\ndata: [DONE]\n\n',
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        )
      );
    vi.stubGlobal("fetch", fetchMock);

    // Probe without token (e.g. local llama.cpp / LM Studio)
    const probe = await probeRemoteProvider({
      type: "openai_compat",
      baseUrl: "http://localhost:1234",
      token: null,
    });
    expect(probe.reachable).toBe(true);
    expect(probe.protocol).toBe("openai_compat");
    expect(probe.chat_models).toEqual(["gpt-4o-mini"]);
    expect(probe.embedding_models).toEqual(["text-embedding-3-small"]);
    expect(fetchMock.mock.calls[0][0]).toBe("http://localhost:1234/v1/models");
    expect(fetchMock.mock.calls[0][1].headers).toEqual({});

    // Stream without token (does not throw browser_credential_missing)
    const chunks: string[] = [];
    const res = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-oai-1",
        driver: "openai_compat",
        provider_id: "prov_oai",
        mode: "stream",
        base_url: "https://api.groq.com/openai/v1",
        model: "llama-3.3-70b-versatile",
        messages: [{ role: "user", content: "hello" }],
        options: { temperature: 0.7, max_tokens: 64, disable_reasoning: true },
      },
      null,
      (delta) => chunks.push(delta)
    );
    expect(chunks.join("")).toBe("Generic OpenAI");
    expect(res.content).toBe("Generic OpenAI");
    expect(fetchMock.mock.calls[1][0]).toBe("https://api.groq.com/openai/v1/chat/completions");
    const sentBody = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(sentBody.reasoning).toBeUndefined();
    expect(sentBody.reasoning_effort).toBeUndefined();
  });

  it("normalizes valid remote URLs and rejects unsafe schemes, credentials, queries, fragments, traversal, and metadata IPs", async () => {
    expect(normalizeRemoteBaseUrl("openai_compat", "https://api.openai.com")).toBe("https://api.openai.com/v1");
    expect(normalizeRemoteBaseUrl("openai_compat", "https://api.groq.com/openai/v1/")).toBe(
      "https://api.groq.com/openai/v1"
    );
    expect(normalizeRemoteBaseUrl("openai_compat", "http://localhost:1234")).toBe("http://localhost:1234/v1");
    expect(normalizeRemoteBaseUrl("openrouter", "")).toBe("https://openrouter.ai/api/v1");
    expect(normalizeRemoteBaseUrl("openrouter", "https://openrouter.ai")).toBe("https://openrouter.ai/api/v1");
    expect(normalizeRemoteBaseUrl("nanogpt", "")).toBe("https://nano-gpt.com/api/v1");
    expect(normalizeRemoteBaseUrl("nanogpt", "https://api.nano-gpt.com")).toBe("https://api.nano-gpt.com/api/v1");
    expect(normalizeRemoteBaseUrl("aihorde", "https://oai.stablehorde.net")).toBe("https://oai.stablehorde.net/v1");
    expect(normalizeRemoteBaseUrl("ollama", "https://ollama.example.com:8443/v1/")).toBe(
      "https://ollama.example.com:8443"
    );
    expect(normalizeRemoteBaseUrl("ollama", "http://192.168.1.50:11434/api")).toBe(
      "http://192.168.1.50:11434"
    );

    const invalidCases: Array<{
      type: "ollama" | "openai_compat" | "openrouter" | "aihorde" | "nanogpt";
      url: string;
    }> = [
      { type: "ollama", url: "" },
      { type: "openai_compat", url: "" },
      { type: "ollama", url: "not-a-url" },
      { type: "ollama", url: "javascript:alert(1)" },
      { type: "ollama", url: "ftp://ollama.example.com" },
      { type: "openrouter", url: "http://openrouter.ai/api/v1" },
      { type: "nanogpt", url: "http://nano-gpt.com/api/v1" },
      { type: "aihorde", url: "http://oai.stablehorde.net/v1" },
      { type: "ollama", url: "https://user:pass@ollama.example.com" },
      { type: "openrouter", url: "https://openrouter.ai/api/v1?x=1" },
      { type: "openrouter", url: "https://openrouter.ai/api/v1#frag" },
      { type: "nanogpt", url: "https://nano-gpt.com/api/v1?x=1" },
      { type: "ollama", url: "https://ollama.example.com/../secret" },
      { type: "ollama", url: "http://169.254.169.254/latest/meta-data" },
      { type: "ollama", url: "http://0.0.0.0:11434" },
      { type: "ollama", url: "http://[::ffff:169.254.169.254]:11434" },
      { type: "ollama", url: "http://[fe80::1]:11434" },
    ];

    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    for (const c of invalidCases) {
      expect(() => normalizeRemoteBaseUrl(c.type, c.url)).toThrow(RemoteDriverError);

      const probe = await probeRemoteProvider({
        type: c.type,
        baseUrl: c.url,
        token: "tok-secret",
      });
      expect(probe.reachable).toBe(false);
      expect(["invalid_url", "blocked_by_policy"]).toContain(probe.error_code);

      await expect(
        runRemoteProviderChat(
          {
            type: "llm.request",
            request_id: "r-bad-url",
            driver: c.type,
            provider_id: "prov_bad",
            mode: "complete",
            base_url: c.url,
            model: "test-model",
            messages: [{ role: "user", content: "hi" }],
            options: { temperature: 0.7, max_tokens: 64 },
          },
          "tok-secret",
          () => {}
        )
      ).rejects.toBeInstanceOf(RemoteDriverError);
    }

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards tools on OpenAI-compat providers and flags HTTP 400/422 tools_unsupported", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          choices: [
            {
              finish_reason: "tool_calls",
              message: {
                content: "",
                tool_calls: [
                  {
                    id: "call_rem_1",
                    type: "function",
                    function: {
                      name: "get_campaign_turns",
                      arguments: '{"start_turn":1,"end_turn":2}',
                    },
                  },
                ],
              },
            },
          ],
          usage: { prompt_tokens: 30, completion_tokens: 14, cost: 0.0021 },
        }),
        { status: 200 }
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    const res = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-rem-tools",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-8b",
        messages: [{ role: "user", content: "Inspect turns" }],
        options: {
          temperature: 0.4,
          max_tokens: 256,
          tools: [{ type: "function", function: { name: "get_campaign_turns" } }],
        },
      },
      "sk-or-test",
      () => {}
    );

    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.tools).toHaveLength(1);
    expect(body.tool_choice).toBe("auto");
    expect(res.tool_calls).toHaveLength(1);
    expect(res.cost_usd).toBeCloseTo(0.0021);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response('{"error":"tools is not supported for this model"}', { status: 422 })
      )
    );
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-rem-unsupported",
          driver: "openai_compat",
          provider_id: "prov_oai",
          mode: "complete",
          base_url: "https://api.example.com/v1",
          model: "prose-only",
          messages: [{ role: "user", content: "hi" }],
          options: {
            temperature: 0.4,
            max_tokens: 256,
            tools: [{ type: "function", function: { name: "search_world_codex" } }],
          },
        },
        "sk-test",
        () => {}
      )
    ).rejects.toMatchObject({ code: "tools_unsupported" });
  });

  it("injects 4-zone cache_control for Claude, omits json_object, strips on 400 retry, and extracts cache usage", async () => {
    const fetchMock = vi
      .fn()
      // 1st call (stream): rejects cache_control -> retries cleanly unwrapped
      .mockResolvedValueOnce(
        new Response('{"error":"unknown field cache_control ttl"}', { status: 400 })
      )
      .mockResolvedValueOnce(
        new Response(
          [
            'data: {"choices":[{"delta":{"content":"Cached reply"}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":5000,"completion_tokens":30,"prompt_tokens_details":{"cached_tokens":4100},"cache_write_tokens":900}}',
            "data: [DONE]",
          ].join("\n"),
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        )
      )
      // 2nd call (complete): Claude structured call omits response_format and extracts Anthropic cache fields
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            choices: [{ finish_reason: "stop", message: { content: '{"ok":true}' } }],
            usage: {
              prompt_tokens: 1200,
              completion_tokens: 15,
              cache_read_input_tokens: 800,
              cache_creation_input_tokens: 200,
            },
          }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", fetchMock);

    const chunks: string[] = [];
    const streamRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-claude-cache",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "anthropic/claude-sonnet-4",
        messages: [
          { role: "system", content: "Zone 1" },
          { role: "assistant", content: "Zone 3" },
          { role: "user", content: "Zone 4" },
        ],
        options: {
          temperature: 0.7,
          max_tokens: 512,
          prompt_cache_ttl: "1h",
          cache_breakpoints: [0, 1],
        },
      },
      "sk-or-test",
      (delta) => chunks.push(delta)
    );

    const firstBody = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(firstBody.messages[0].content).toEqual([
      { type: "text", text: "Zone 1", cache_control: { type: "ephemeral", ttl: "1h" } },
    ]);
    expect(firstBody.messages[1].content).toEqual([
      { type: "text", text: "Zone 3", cache_control: { type: "ephemeral", ttl: "1h" } },
    ]);
    expect(firstBody.messages[2].content).toBe("Zone 4");

    const retryBody = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(retryBody.messages[0].content).toBe("Zone 1");
    expect(retryBody.messages[1].content).toBe("Zone 3");
    expect(chunks.join("")).toBe("Cached reply");
    expect(streamRes.cache_read_tokens).toBe(4100);
    expect(streamRes.cache_creation_tokens).toBe(900);

    const compRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-claude-json",
        driver: "openai_compat",
        provider_id: "prov_proxy",
        mode: "complete",
        base_url: "https://proxy.example.com/v1",
        model: "claude-3.7-sonnet",
        messages: [{ role: "user", content: "Return json" }],
        options: {
          temperature: 0.2,
          max_tokens: 256,
          json_mode: true,
          prompt_cache_ttl: "5m",
          cache_breakpoints: [0],
        },
      },
      "sk-proxy",
      () => {}
    );
    const compBody = JSON.parse(fetchMock.mock.calls[2][1].body);
    expect(compBody.response_format).toBeUndefined();
    expect(compBody.messages[0].content).toBe("Return json");
    expect(compRes.cache_read_tokens).toBe(800);
    expect(compRes.cache_creation_tokens).toBe(200);
  });

  it("sends stream_options on non-AIHorde streams, strips stream_options on 400, avoids false 400 retries, and avoids zero-masking", async () => {
    // 1. OpenRouter stream sends stream_options and retries without it on 400
    const streamRetryFetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response('{"error":{"message":"unknown parameter stream_options"}}', { status: 400 })
      )
      .mockResolvedValueOnce(
        new Response(
          [
            'data: {"choices":[{"delta":{"content":"Ok"}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":100,"completion_tokens":5}}',
            "data: [DONE]",
          ].join("\n"),
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        )
      );
    vi.stubGlobal("fetch", streamRetryFetch);

    const streamOut = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-stream-opts",
        driver: "openrouter",
        provider_id: "prov_or",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "anthropic/claude-sonnet-4",
        messages: [{ role: "user", content: "Hello" }],
        options: { temperature: 0.7, max_tokens: 128 },
      },
      "sk-or-test",
      () => {}
    );
    expect(streamOut.content).toBe("Ok");
    const firstStreamPayload = JSON.parse(streamRetryFetch.mock.calls[0][1].body);
    expect(firstStreamPayload.stream_options).toEqual({ include_usage: true });
    const retriedStreamPayload = JSON.parse(streamRetryFetch.mock.calls[1][1].body);
    expect(retriedStreamPayload.stream_options).toBeUndefined();

    // 2. AI Horde stream omits stream_options
    const hordeFetch = vi.fn().mockResolvedValueOnce(
      new Response(
        ['data: {"choices":[{"delta":{"content":"Horde"}}]}', "data: [DONE]"].join("\n"),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      )
    );
    vi.stubGlobal("fetch", hordeFetch);
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-horde-stream",
        driver: "aihorde",
        provider_id: "prov_horde",
        mode: "stream",
        base_url: "https://oai.stablehorde.net/v1",
        model: "some-model",
        messages: [{ role: "user", content: "Hi" }],
        options: { temperature: 0.7, max_tokens: 64 },
      },
      "0000000000",
      () => {}
    );
    expect(JSON.parse(hordeFetch.mock.calls[0][1].body).stream_options).toBeUndefined();

    // 3. Unrelated 400 (context length exceeded) does NOT trigger spurious duplicate retry
    const noRetryFetch = vi.fn().mockResolvedValueOnce(
      new Response(
        '{"error":{"type":"invalid_request_error","message":"maximum context length exceeded"}}',
        { status: 400 }
      )
    );
    vi.stubGlobal("fetch", noRetryFetch);
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-no-false-retry",
          driver: "openrouter",
          provider_id: "prov_or",
          mode: "stream",
          base_url: "https://openrouter.ai/api/v1",
          model: "anthropic/claude-sonnet-4",
          messages: [
            { role: "system", content: "Zone 1" },
            { role: "user", content: "Zone 4" },
          ],
          options: {
            temperature: 0.7,
            max_tokens: 256,
            prompt_cache_ttl: "5m",
            cache_breakpoints: [0],
          },
        },
        "sk-or-test",
        () => {}
      )
    ).rejects.toMatchObject({ code: "inference_failed" });
    expect(noRetryFetch).toHaveBeenCalledTimes(1);

    // 4. extractCacheUsage does not let cached_tokens: 0 mask cache_read_input_tokens: 900
    expect(
      extractCacheUsage({
        prompt_tokens_details: { cached_tokens: 0 },
        cache_read_input_tokens: 900,
      })
    ).toEqual({ cache_read_tokens: 900, cache_creation_tokens: null });
    expect(
      extractCacheUsage({ prompt_tokens_details: { cached_tokens: 0 } })
    ).toEqual({ cache_read_tokens: 0, cache_creation_tokens: null });
  });

  it("caches reasoning step-downs monotonically, prevents fallback/transient poisoning, and invalidates on valid probes", async () => {
    // 1. Reasoning step-down caches minimal and skips repeat 400s; deeper catalog effort never regresses.
    const stepFetch = vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      if (body?.reasoning?.effort === "none") {
        return new Response(JSON.stringify({ error: "reasoning effort none unsupported" }), { status: 400 });
      }
      return new Response(
        JSON.stringify({ choices: [{ message: { content: "ok" }, finish_reason: "stop" }] }),
        { status: 200 }
      );
    });
    vi.stubGlobal("fetch", stepFetch);

    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-mono-1",
        driver: "openrouter",
        provider_id: "prov_mono",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 128, disable_reasoning: true },
      },
      "sk-or-live",
      () => {}
    );
    expect(stepFetch).toHaveBeenCalledTimes(2);

    stepFetch.mockClear();
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-mono-2",
        driver: "openrouter",
        provider_id: "prov_mono",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
        messages: [{ role: "user", content: "hi2" }],
        options: { temperature: 0.7, max_tokens: 128, disable_reasoning: true },
      },
      "sk-or-live",
      () => {}
    );
    expect(stepFetch).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(stepFetch.mock.calls[0][1].body)).reasoning).toEqual({
      effort: "minimal",
      exclude: true,
    });

    // Deeper catalog effort ("low") must NOT step backwards to cached "minimal".
    stepFetch.mockClear();
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-mono-3",
        driver: "openrouter",
        provider_id: "prov_mono",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
        messages: [{ role: "user", content: "hi3" }],
        options: {
          temperature: 0.7,
          max_tokens: 128,
          disable_reasoning: true,
          reasoning_supported_efforts: ["high", "medium", "low"],
        },
      },
      "sk-or-live",
      () => {}
    );
    expect(stepFetch).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(stepFetch.mock.calls[0][1].body)).reasoning).toEqual({
      effort: "low",
      exclude: true,
    });

    // 2. All-failed 400s, stream_options-only retries, and AI Horde model fallbacks do NOT cache entries.
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: "always bad" }), { status: 400 }))
    );
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-fail",
          driver: "openai_compat",
          provider_id: "prov_fail",
          mode: "complete",
          base_url: "https://fail.example.com/v1",
          model: "fail-m",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 64, samplers: { min_p: 0.05 } },
        },
        "sk-x",
        () => {}
      )
    ).rejects.toMatchObject({ code: "inference_failed" });
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_fail",
        rootUrl: "https://fail.example.com/v1",
        model: "fail-m",
      })
    ).toBeNull();

    // Trap 5 ordering: response_format error containing a non-sampler marker ("context window")
    // still strips response_format first, AND creates zero capability cache entries.
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        if ("response_format" in body) {
          return new Response(
            JSON.stringify({ error: "response_format not supported for context window" }),
            { status: 400 }
          );
        }
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "rf ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );
    const rfTrapRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-rf-only",
        driver: "openai_compat",
        provider_id: "prov_rf",
        mode: "complete",
        base_url: "https://rf.example.com/v1",
        model: "rf-m",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 64, json_mode: true },
      },
      "sk-x",
      () => {}
    );
    expect(rfTrapRes.content).toBe("rf ok");
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_rf",
        rootUrl: "https://rf.example.com/v1",
        model: "rf-m",
      })
    ).toBeNull();

    // stream_options-only retry must NOT create a capability cache entry.
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(String(init.body));
        if ("stream_options" in body) {
          return new Response(JSON.stringify({ error: "unknown parameter stream_options" }), { status: 400 });
        }
        return new Response(
          ['data: {"choices":[{"delta":{"content":"stream opts ok"}}]}', "data: [DONE]"].join("\n"),
          { status: 200, headers: { "Content-Type": "text/event-stream" } }
        );
      })
    );
    const streamOptsRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-stream-opts-only",
        driver: "openrouter",
        provider_id: "prov_stream_opts_only",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "stream-opts-m",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 64 },
      },
      "sk-or-live",
      () => {}
    );
    expect(streamOptsRes.content).toBe("stream opts ok");
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_stream_opts_only",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "stream-opts-m",
      })
    ).toBeNull();

    // Trap 5 ordering: reasoning error containing "context window" still steps down reasoning first.
    const orTrapFetch = vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      if (body?.reasoning?.effort === "none") {
        return new Response(
          JSON.stringify({ error: "reasoning effort invalid for context window" }),
          { status: 400 }
        );
      }
      return new Response(
        JSON.stringify({ choices: [{ message: { content: "reasoning trap5 ok" }, finish_reason: "stop" }] }),
        { status: 200 }
      );
    });
    vi.stubGlobal("fetch", orTrapFetch);
    const orTrapRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-or-trap5",
        driver: "openrouter",
        provider_id: "prov_or_trap5",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "trap5-m",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 64, disable_reasoning: true },
      },
      "sk-or-live",
      () => {}
    );
    expect(orTrapRes.content).toBe("reasoning trap5 ok");
    expect(orTrapFetch).toHaveBeenCalledTimes(2);

    // AI Horde resolveModelFallback after prior 400 retry must NOT poison Model A or Model B cache entries.
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/models")) {
          return new Response(JSON.stringify({ data: [{ id: "horde-fallback" }] }), { status: 200 });
        }
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (body.model === "horde-primary" && "min_p" in body) {
          return new Response(JSON.stringify({ error: "min_p rejected" }), { status: 400 });
        }
        if (body.model === "horde-primary") {
          return new Response(JSON.stringify({ error: "model unavailable" }), { status: 404 });
        }
        return new Response(
          JSON.stringify({ choices: [{ message: { content: "horde fallback ok" }, finish_reason: "stop" }] }),
          { status: 200 }
        );
      })
    );
    const fbRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-horde-fb",
        driver: "aihorde",
        provider_id: "prov_horde_fb",
        mode: "complete",
        base_url: "https://oai.stablehorde.net/v1",
        model: "horde-primary",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 64, samplers: { min_p: 0.05 } },
      },
      "0000000000",
      () => {}
    );
    expect(fbRes.content).toBe("horde fallback ok");
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_horde_fb",
        rootUrl: "https://oai.stablehorde.net/v1",
        model: "horde-primary",
      })
    ).toBeNull();
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_horde_fb",
        rootUrl: "https://oai.stablehorde.net/v1",
        model: "horde-fallback",
      })
    ).toBeNull();

    // probeRemoteProvider invalidates saved providerId & draft rootUrl (only after URL normalization succeeds).
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_mono",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
      })
    ).not.toBeNull();

    await probeRemoteProvider({
      type: "openrouter",
      providerId: "prov_mono",
      baseUrl: "not a valid url",
      token: "sk-or-live",
    });
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_mono",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
      })
    ).not.toBeNull();

    vi.stubGlobal(
      "fetch",
      vi.fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ data: {} }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ data: [] }), { status: 200 }))
    );
    await probeRemoteProvider({
      type: "openrouter",
      providerId: "prov_mono",
      baseUrl: "https://openrouter.ai/api/v1",
      token: "sk-or-live",
    });
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_mono",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-next",
      })
    ).toBeNull();

    // Draft probe (no providerId) invalidates matching rootUrl entry.
    vi.stubGlobal("fetch", stepFetch);
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-draft",
        driver: "openrouter",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-draft",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 64, disable_reasoning: true },
      },
      "sk-or-live",
      () => {}
    );
    expect(
      getCachedRemoteCapabilities({
        providerScope: "openrouter",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-draft",
      })
    ).not.toBeNull();

    vi.stubGlobal(
      "fetch",
      vi.fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ data: {} }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ data: [] }), { status: 200 }))
    );
    await probeRemoteProvider({
      type: "openrouter",
      baseUrl: "https://openrouter.ai/api/v1",
      token: "sk-or-live",
    });
    expect(
      getCachedRemoteCapabilities({
        providerScope: "openrouter",
        rootUrl: "https://openrouter.ai/api/v1",
        model: "qwen/qwen3-draft",
      })
    ).toBeNull();
  });

  it("supports explicit reasoning effort clamping, exclude fallback, cross-effort cache isolation, SSE reasoning_tokens, and JSON-only salvage", async () => {
    clearRemoteCapabilityCache();
    // 1) Explicit "medium" clamps to ["low","high"] -> "low" with exclude fallback on 400
    const explicitFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"error":"exclude not allowed"}', { status: 400 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            choices: [{ finish_reason: "stop", message: { content: "Clamped reply" } }],
            usage: {
              prompt_tokens: 50,
              completion_tokens: 30,
              completion_tokens_details: { reasoning_tokens: 14 },
            },
          }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", explicitFetch);

    const resExplicit = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-explicit-clamp",
        driver: "openrouter",
        provider_id: "prov_clamp",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "google/gemini-clamp",
        messages: [{ role: "user", content: "hi" }],
        options: {
          temperature: 0.7,
          max_tokens: 512,
          reasoning_effort: "medium",
          reasoning_supported_efforts: ["low", "high"],
        },
      },
      "sk-or-test",
      () => {}
    );
    expect(JSON.parse(explicitFetch.mock.calls[0][1].body).reasoning).toEqual({
      effort: "low",
      exclude: true,
    });
    expect(JSON.parse(explicitFetch.mock.calls[1][1].body).reasoning).toEqual({ effort: "low" });
    expect(resExplicit.reasoning_tokens).toBe(14);

    // 2) Cross-effort cache isolation: "off" omit step-down must NOT strip explicit "high"
    const isolationFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"error":"reasoning none invalid"}', { status: 400 }))
      .mockResolvedValueOnce(new Response('{"error":"reasoning minimal invalid"}', { status: 400 }))
      .mockResolvedValueOnce(new Response('{"error":"reasoning low invalid"}', { status: 400 }))
      .mockResolvedValueOnce(new Response('{"error":"reasoning exclude invalid"}', { status: 400 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: "Ok off" } }] }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: "Ok high" } }] }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", isolationFetch);

    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-iso-off",
        driver: "openrouter",
        provider_id: "prov_iso",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "model/iso",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 256, reasoning_effort: "off" },
      },
      "sk-or-test",
      () => {}
    );
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-iso-high",
        driver: "openrouter",
        provider_id: "prov_iso",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "model/iso",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 512, reasoning_effort: "high" },
      },
      "sk-or-test",
      () => {}
    );
    expect(JSON.parse(isolationFetch.mock.calls[5][1].body).reasoning).toEqual({
      effort: "high",
      exclude: true,
    });

    // 3) Explicit effort complete rejection sets reasoningParamUnsupported
    const unsupFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"error":"reasoning unsupported"}', { status: 400 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: "Plain" } }] }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", unsupFetch);
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-unsup",
        driver: "openai_compat",
        provider_id: "prov_unsup",
        mode: "complete",
        base_url: "https://api.example.com/v1",
        model: "plain-model",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 256, reasoning_effort: "medium" },
      },
      "sk-test",
      () => {}
    );
    expect(
      getCachedRemoteCapabilities({
        providerScope: "prov_unsup",
        rootUrl: "https://api.example.com/v1",
        model: "plain-model",
      })?.reasoningParamUnsupported
    ).toBe(true);

    // 4) SSE reasoning_tokens extraction without leaking reasoning delta, plus JSON-only salvage
    const encoder = new TextEncoder();
    const sseBody = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode('data: {"choices":[{"delta":{"reasoning":"secret thought","content":"Visible "}}]}\n\n')
        );
        controller.enqueue(
          encoder.encode(
            'data: {"choices":[{"delta":{"content":"prose"},"finish_reason":"stop"}],"usage":{"prompt_tokens":25,"completion_tokens":35,"completion_tokens_details":{"reasoning_tokens":19}}}\n\n'
          )
        );
        controller.enqueue(encoder.encode("data: [DONE]\n\n"));
        controller.close();
      },
    });
    const salvageFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(sseBody, { status: 200, headers: { "Content-Type": "text/event-stream" } }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            choices: [{ finish_reason: "stop", message: { content: "", reasoning_content: '{"salvaged":true}' } }],
          }),
          { status: 200 }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            choices: [{ finish_reason: "stop", message: { content: "", reasoning_content: '{"ignored":true}' } }],
          }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", salvageFetch);

    const sseChunks: string[] = [];
    const sseRes = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-sse-reason",
        driver: "openrouter",
        provider_id: "prov_sse",
        mode: "stream",
        base_url: "https://openrouter.ai/api/v1",
        model: "google/gemini-3-flash",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 256, reasoning_effort: "low" },
      },
      "sk-or-test",
      (delta) => sseChunks.push(delta)
    );
    expect(sseChunks.join("")).toBe("Visible prose");
    expect(sseChunks.join("")).not.toContain("secret thought");
    expect(sseRes.reasoning_tokens).toBe(19);

    const salvaged = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-salvage-json",
        driver: "openrouter",
        provider_id: "prov_salvage",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "google/gemini-3-flash",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.2, max_tokens: 256, json_mode: true },
      },
      "sk-or-test",
      () => {}
    );
    expect(salvaged.content).toBe('{"salvaged":true}');

    const notSalvaged = await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-salvage-prose",
        driver: "openrouter",
        provider_id: "prov_salvage",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "google/gemini-3-flash",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 256, json_mode: false },
      },
      "sk-or-test",
      () => {}
    );
    expect(notSalvaged.content).toBe("");

    // 5) Explicit "minimal" with exclude rejected drops exclude -> omits reasoning (never shifts to "low")
    const minimalFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"error":"exclude rejected"}', { status: 400 }))
      .mockResolvedValueOnce(new Response('{"error":"effort rejected"}', { status: 400 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: "Plain minimal" } }] }),
          { status: 200 }
        )
      );
    vi.stubGlobal("fetch", minimalFetch);
    await runRemoteProviderChat(
      {
        type: "llm.request",
        request_id: "r-min-explicit",
        driver: "openrouter",
        provider_id: "prov_min",
        mode: "complete",
        base_url: "https://openrouter.ai/api/v1",
        model: "model/min-explicit",
        messages: [{ role: "user", content: "hi" }],
        options: { temperature: 0.7, max_tokens: 256, reasoning_effort: "minimal" },
      },
      "sk-or-test",
      () => {}
    );
    expect(JSON.parse(minimalFetch.mock.calls[0][1].body).reasoning).toEqual({
      effort: "minimal",
      exclude: true,
    });
    expect(JSON.parse(minimalFetch.mock.calls[1][1].body).reasoning).toEqual({ effort: "minimal" });
    expect("reasoning" in JSON.parse(minimalFetch.mock.calls[2][1].body)).toBe(false);

    // 6) AI Horde fails fast on fatal non-sampler errors without stripping reasoning_effort
    const hordeFailFast = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"error":"context_length_exceeded"}', { status: 400 }));
    vi.stubGlobal("fetch", hordeFailFast);
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r-horde-failfast",
          driver: "aihorde",
          provider_id: "prov_horde_ff",
          mode: "complete",
          base_url: "https://oai.stablehorde.net/v1",
          model: "horde/model",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 256, reasoning_effort: "off" },
        },
        "horde-test-key",
        () => {}
      )
    ).rejects.toThrow(/400/);
    expect(hordeFailFast).toHaveBeenCalledTimes(1);
  });
});
