import { ProviderModelInfo } from "../types";
import {
  BrowserOllamaProbeOutcome,
  extractOllamaUsage,
  RelayDriverResult,
  RelayLlmRequest,
} from "./types";
import { filterOllamaSamplers } from "./samplerFilter";
import {
  estimateThinkingTokens,
  mapOllamaThinkValue,
  nextOllamaThinkRetry,
} from "./reasoningFallback";

const EMBED_KEYWORDS = [
  "embed",
  "minilm",
  "bge-",
  "nomic-embed",
  "mxbai-embed",
  "arctic-embed",
];

function isEmbeddingName(name: string): boolean {
  const lower = name.toLowerCase();
  return EMBED_KEYWORDS.some((kw) => lower.includes(kw));
}

const LOOPBACK_HOSTS: Record<string, string> = {
  localhost: "localhost",
  "127.0.0.1": "127.0.0.1",
  "[::1]": "[::1]",
  "::1": "[::1]",
};

/**
 * Validate and normalize a browser-local Ollama base URL to a loopback origin.
 * Rejects non-HTTP(S) schemes, credentials, queries, fragments, non-loopback hosts, and custom paths.
 */
export function normalizeOllamaRoot(rawUrl: string | undefined): string {
  const trimmed = (rawUrl ?? "").trim();
  if (!trimmed) {
    return "http://localhost:11434";
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("Local Ollama URL is not a valid URL.");
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Local Ollama URL must use http:// or https://.");
  }
  const protocol = parsed.protocol === "https:" ? "https:" : "http:";

  if (parsed.username || parsed.password) {
    throw new Error("Credentials in the Local Ollama URL are not allowed.");
  }
  if (parsed.search || parsed.hash) {
    throw new Error("Local Ollama URL must not contain a query string or fragment.");
  }

  const hostKey = parsed.hostname.toLowerCase();
  const safeHost = Object.prototype.hasOwnProperty.call(LOOPBACK_HOSTS, hostKey)
    ? LOOPBACK_HOSTS[hostKey]
    : null;
  if (!safeHost) {
    throw new Error("Browser-local Ollama must use a loopback address (localhost, 127.0.0.1, or [::1]).");
  }

  let portSuffix = "";
  if (parsed.port) {
    const portNum = Number.parseInt(parsed.port, 10);
    if (!Number.isInteger(portNum) || portNum < 1 || portNum > 65535 || String(portNum) !== parsed.port) {
      throw new Error("Local Ollama URL has an invalid port.");
    }
    portSuffix = `:${portNum}`;
  }

  let path = parsed.pathname.replace(/\/+$/, "");
  if (path.endsWith("/v1")) {
    path = path.slice(0, -3).replace(/\/+$/, "");
  } else if (path.endsWith("/api")) {
    path = path.slice(0, -4).replace(/\/+$/, "");
  }
  if (path !== "") {
    throw new Error("Local Ollama URL must not contain a custom path.");
  }

  return `${protocol}//${safeHost}${portSuffix}`;
}

/**
 * Browser Relay (calling http://localhost / 127.0.0.1 from the browser) requires a Secure Context
 * (HTTPS or loopback localhost/127.0.0.1). Plain http:// on a remote/LAN host is blocked.
 */
export function isSecureContextForRelay(
  win: { isSecureContext?: boolean } | undefined = typeof window !== "undefined" ? window : undefined
): boolean {
  if (!win) return true;
  if (typeof win.isSecureContext === "boolean") {
    return win.isSecureContext;
  }
  return true;
}

function loopbackFetchInit(init: RequestInit): RequestInit {
  // targetAddressSpace is part of the Local Network Access spec (Chrome/Firefox).
  return {
    ...init,
    mode: "cors",
    credentials: "omit",
    targetAddressSpace: "loopback",
  } as RequestInit;
}

function parseOllamaTags(payload: any): ProviderModelInfo[] {
  const raw = Array.isArray(payload?.models) ? payload.models : [];
  return raw
    .filter((m: any) => typeof m?.name === "string" && m.name.trim())
    .map((m: any) => {
      const name = String(m.name);
      const sizeBytes = typeof m.size === "number" ? m.size : 0;
      const details = m.details && typeof m.details === "object" ? m.details : {};
      return {
        name,
        size_mb: Math.round(sizeBytes / (1024 * 1024)),
        parameter_size: String(details.parameter_size || ""),
        quantization_level: String(details.quantization_level || ""),
        family: String(details.family || ""),
        is_embedding: isEmbeddingName(name),
      };
    });
}

function parseOpenAiModels(payload: any): ProviderModelInfo[] {
  const raw = Array.isArray(payload?.data) ? payload.data : [];
  return raw
    .filter((m: any) => typeof m?.id === "string" && m.id.trim())
    .map((m: any) => {
      const name = String(m.id);
      return {
        name,
        size_mb: 0,
        parameter_size: "",
        quantization_level: "",
        family: "",
        is_embedding: isEmbeddingName(name),
      };
    });
}

export async function probeBrowserOllama(
  baseUrl?: string,
  signal?: AbortSignal
): Promise<BrowserOllamaProbeOutcome> {
  let root: string;
  try {
    root = normalizeOllamaRoot(baseUrl);
  } catch (err: any) {
    return {
      reachable: false,
      protocol: null,
      models: [],
      error_code: "bad_payload",
      error: err?.message || "Invalid Local Ollama URL.",
    };
  }
  const timeoutCtrl = new AbortController();
  const timer = setTimeout(() => timeoutCtrl.abort(), 5000);
  const combinedSignal =
    signal && typeof (AbortSignal as any).any === "function"
      ? (AbortSignal as any).any([signal, timeoutCtrl.signal])
      : timeoutCtrl.signal;

  try {
    const resp = await fetch(`${root}/api/tags`, loopbackFetchInit({ method: "GET", signal: combinedSignal }));
    if (resp.ok) {
      const data = await resp.json();
      return {
        reachable: true,
        protocol: "ollama_native",
        models: parseOllamaTags(data),
        error_code: null,
        error: null,
      };
    }
    if (resp.status === 404) {
      const oaiResp = await fetch(
        `${root}/v1/models`,
        loopbackFetchInit({ method: "GET", signal: combinedSignal })
      );
      if (oaiResp.ok) {
        const data = await oaiResp.json();
        return {
          reachable: true,
          protocol: "openai_compat",
          models: parseOpenAiModels(data),
          error_code: null,
          error: null,
        };
      }
      return {
        reachable: false,
        protocol: null,
        models: [],
        error_code: "not_found",
        error: `HTTP ${oaiResp.status} from ${root}`,
      };
    }
    return {
      reachable: false,
      protocol: null,
      models: [],
      error_code: "bad_payload",
      error: `Ollama returned HTTP ${resp.status}.`,
    };
  } catch (err: any) {
    if (err?.name === "AbortError") {
      return {
        reachable: false,
        protocol: null,
        models: [],
        error_code: "timeout",
        error: `Timed out reaching ${root}.`,
      };
    }
    const isNetworkCors = err instanceof TypeError;
    let corsConfirmed = false;
    if (isNetworkCors && !signal?.aborted) {
      // Best-effort secondary no-cors check: an opaque resolution confirms Ollama is running and CORS blocked access.
      const noCorsCtrl = new AbortController();
      const noCorsTimer = setTimeout(() => noCorsCtrl.abort(), 1500);
      const onParentAbort = () => noCorsCtrl.abort();
      signal?.addEventListener("abort", onParentAbort, { once: true });
      const noCorsSignal =
        signal && typeof (AbortSignal as any).any === "function"
          ? (AbortSignal as any).any([signal, noCorsCtrl.signal])
          : noCorsCtrl.signal;
      try {
        await fetch(`${root}/api/tags`, {
          method: "GET",
          mode: "no-cors",
          credentials: "omit",
          targetAddressSpace: "loopback",
          signal: noCorsSignal,
        } as RequestInit);
        corsConfirmed = true;
      } catch {
        corsConfirmed = false;
      } finally {
        clearTimeout(noCorsTimer);
        signal?.removeEventListener("abort", onParentAbort);
      }
    }
    const originText = typeof window !== "undefined" ? window.location.origin : "*";
    return {
      reachable: false,
      protocol: null,
      models: [],
      error_code: "connect_refused",
      error: isNetworkCors
        ? corsConfirmed
          ? `Ollama is running at ${root}, but blocked browser access. Allow OLLAMA_ORIGINS="${originText}" and restart Ollama.`
          : `Could not reach Ollama at ${root}. Make sure Ollama is running and Local Network Access is allowed.`
        : err?.message || `Could not reach ${root}.`,
      needsCorsOrLnaSetup: isNetworkCors,
      corsConfirmed: isNetworkCors ? corsConfirmed : undefined,
    };
  } finally {
    clearTimeout(timer);
  }
}

function isToolsUnsupportedErrorText(errLower: string): boolean {
  return (
    errLower.includes("does not support tools") ||
    errLower.includes("support tool") ||
    errLower.includes("tools is not supported") ||
    errLower.includes("tools are not supported") ||
    errLower.includes("tool calling is not supported") ||
    errLower.includes("does not support function")
  );
}

export async function runBrowserOllamaChat(
  req: RelayLlmRequest,
  onChunk: (delta: string) => void,
  signal?: AbortSignal
): Promise<RelayDriverResult> {
  const root = normalizeOllamaRoot(req.base_url);
  const url = `${root}/api/chat`;
  const opts: Record<string, unknown> = {
    temperature: req.options.temperature,
    num_predict: req.options.max_tokens,
    ...filterOllamaSamplers(req.options.samplers),
  };
  if (req.options.context_size != null) {
    opts.num_ctx = req.options.context_size;
  }

  const effReasoning =
    "reasoning_effort" in req.options
      ? (req.options.reasoning_effort ?? null)
      : req.options.disable_reasoning === false
        ? null
        : "off";
  const thinkVal = mapOllamaThinkValue(effReasoning);
  const basePayload: Record<string, unknown> = {
    model: req.model,
    messages: req.messages,
    stream: req.mode === "stream",
    keep_alive: req.options.keep_alive ?? "30m",
    options: opts,
  };
  if (thinkVal !== undefined) {
    basePayload.think = thinkVal;
  }
  if (req.options.tools && req.options.tools.length > 0 && req.mode === "complete") {
    basePayload.tools = req.options.tools;
  } else if (req.options.json_schema) {
    basePayload.format = req.options.json_schema;
  } else if (req.options.json_mode) {
    basePayload.format = "json";
  }

  const postChat = async (payload: Record<string, unknown>) =>
    fetch(
      url,
      loopbackFetchInit({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      })
    );

  let activePayload = { ...basePayload };
  let resp = await postChat(activePayload);
  let cached400Text = "";
  let ollamaRetries = 0;
  while (resp.status === 400 && ollamaRetries < 2) {
    cached400Text = await resp.text().catch(() => "");
    if (isToolsUnsupportedErrorText(cached400Text.toLowerCase())) {
      const err = new Error(`Ollama model '${req.model}' does not support native tools.`);
      (err as Error & { code?: string }).code = "tools_unsupported";
      throw err;
    }
    const retryPayload = nextOllamaThinkRetry(activePayload);
    if (!retryPayload) break;
    ollamaRetries += 1;
    if (!("think" in retryPayload) && req.mode === "complete") {
      retryPayload.options = {
        ...opts,
        num_predict: Math.max(req.options.max_tokens * 3, 4096),
      };
    }
    activePayload = retryPayload;
    resp = await postChat(activePayload);
  }
  if (resp.status === 400) {
    cached400Text = await resp.text().catch(() => "");
    if (isToolsUnsupportedErrorText(cached400Text.toLowerCase())) {
      const err = new Error(`Ollama model '${req.model}' does not support native tools.`);
      (err as Error & { code?: string }).code = "tools_unsupported";
      throw err;
    }
  }

  if (resp.status === 404) {
    const errText = await resp.text();
    if (errText.toLowerCase().includes("model") && errText.toLowerCase().includes("not found")) {
      throw new Error(
        `Ollama model '${req.model}' is not installed locally. Run \`ollama pull ${req.model}\` or select an installed model.`
      );
    }
    throw new Error(`Ollama endpoint ${url} returned 404: ${errText}`);
  }

  if (!resp.ok) {
    const errText = cached400Text || (await resp.text().catch(() => ""));
    throw new Error(`Local Ollama error (HTTP ${resp.status}): ${errText || resp.statusText}`);
  }

  if (req.mode === "stream") {
    if (!resp.body) {
      throw new Error("Ollama streaming response had no body.");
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
      let newlineIdx = buffer.indexOf("\n");
      while (newlineIdx !== -1) {
        const line = buffer.slice(0, newlineIdx).trim();
        buffer = buffer.slice(newlineIdx + 1);
        if (line) {
          try {
            const chunk = JSON.parse(line);
            const tDelta = chunk?.message?.thinking;
            if (typeof tDelta === "string" && tDelta.length > 0) {
              thinkingChars += tDelta.length;
            }
            const delta = chunk?.message?.content;
            if (typeof delta === "string" && delta.length > 0) {
              fullContent += delta;
              onChunk(delta);
            }
            if (chunk?.done) {
              doneReason = chunk?.done_reason || null;
              return {
                content: fullContent,
                done_reason: doneReason,
                reasoning_tokens: thinkingChars > 0 ? Math.max(1, Math.floor(thinkingChars / 4)) : null,
                ...extractOllamaUsage(chunk),
              };
            }
          } catch {
            // ignore partial/malformed NDJSON line
          }
        }
        newlineIdx = buffer.indexOf("\n");
      }
    }
    if (buffer.trim()) {
      try {
        const chunk = JSON.parse(buffer.trim());
        const tDelta = chunk?.message?.thinking;
        if (typeof tDelta === "string" && tDelta.length > 0) {
          thinkingChars += tDelta.length;
        }
        const delta = chunk?.message?.content;
        if (typeof delta === "string" && delta.length > 0) {
          fullContent += delta;
          onChunk(delta);
        }
        doneReason = chunk?.done_reason || doneReason;
      } catch {
        // ignore trailing partial bytes
      }
    }
    return {
      content: fullContent,
      done_reason: doneReason,
      reasoning_tokens: thinkingChars > 0 ? Math.max(1, Math.floor(thinkingChars / 4)) : null,
    };
  }

  const data = await resp.json();
  const msg = data?.message || {};
  const content = String(msg.content || "").trim();
  const thinking = String(msg.thinking || "").trim();
  const toolCalls = Array.isArray(msg.tool_calls) ? msg.tool_calls : undefined;
  if (content || (toolCalls && toolCalls.length > 0)) {
    return {
      content,
      thinking,
      done_reason: data?.done_reason || null,
      reasoning_tokens: estimateThinkingTokens(thinking),
      ...extractOllamaUsage(data),
      tool_calls: toolCalls,
    };
  }

  if (req.options.json_schema || data?.done_reason === "length") {
    const fallbackPayload: Record<string, unknown> = {
      ...activePayload,
      options: {
        ...opts,
        num_predict: Math.max(req.options.max_tokens * 3, 4096),
      },
    };
    if (req.options.json_schema) {
      fallbackPayload.format = "json";
    }
    const retryResp = await postChat(fallbackPayload);
    if (retryResp.ok) {
      const retryData = await retryResp.json();
      const retryMsg = retryData?.message || {};
      const retryContent = String(retryMsg.content || "").trim();
      const retryThinking = String(retryMsg.thinking || "").trim();
      if (retryContent) {
        return {
          content: retryContent,
          thinking: retryThinking,
          done_reason: retryData?.done_reason || null,
          reasoning_tokens: estimateThinkingTokens(retryThinking),
          ...extractOllamaUsage(retryData),
        };
      }
      if ((req.options.json_mode || req.options.json_schema) && retryThinking.includes("{")) {
        return {
          content: "",
          thinking: retryThinking,
          done_reason: retryData?.done_reason || null,
          reasoning_tokens: estimateThinkingTokens(retryThinking),
          ...extractOllamaUsage(retryData),
        };
      }
    }
  }

  return {
    content,
    thinking,
    done_reason: data?.done_reason || null,
    reasoning_tokens: estimateThinkingTokens(thinking),
    ...extractOllamaUsage(data),
  };
}
