import type { InitProgressReport, MLCEngineInterface, ResponseFormat } from "@mlc-ai/web-llm";
import {
  ContextClampNotice,
  RelayDriverResult,
  RelayLlmRequest,
  WebGpuFailureRecovery,
  WebGpuProgress,
  WebGpuSpeedMetrics,
} from "./types";
import {
  checkWebGpuAdapter,
  classifyWebGpuError,
  recommendFallbackModel,
} from "./webgpuCapabilities";
import { clampWebGpuContext } from "./webgpuCatalog";
import { filterWebGpuSamplers } from "./samplerFilter";

export interface WebGpuStateListener {
  onProgress?: (progress: WebGpuProgress | null) => void;
  onLoadedModelChange?: (model: string | null) => void;
  onContextClamped?: (notice: ContextClampNotice) => void;
  onFailureRecovery?: (recovery: WebGpuFailureRecovery) => void;
  onSpeedMetrics?: (metrics: WebGpuSpeedMetrics) => void;
}

export interface WebGpuDriverDeps {
  checkAdapter?: typeof checkWebGpuAdapter;
  createWorker?: () => Worker;
  createEngine?: (
    worker: Worker,
    model: string,
    opts: { initProgressCallback: (report: InitProgressReport) => void },
    chatOpts?: { context_window_size: number }
  ) => Promise<MLCEngineInterface>;
  now?: () => number;
}

export function deriveWebGpuEvalDurationMs(params: {
  completionTokens: number | null;
  decodeTokensPerSec: number | null;
  firstTokenMs: number | null;
  genStartMs: number;
  endMs: number;
}): number {
  const { completionTokens, decodeTokensPerSec, firstTokenMs, genStartMs, endMs } = params;
  if (
    completionTokens !== null &&
    Number.isFinite(completionTokens) &&
    completionTokens > 0 &&
    decodeTokensPerSec !== null &&
    Number.isFinite(decodeTokensPerSec) &&
    decodeTokensPerSec > 0
  ) {
    return Math.max(1, Math.round((completionTokens / decodeTokensPerSec) * 1000));
  }
  if (firstTokenMs !== null && Number.isFinite(firstTokenMs) && endMs > firstTokenMs) {
    return Math.max(1, Math.round(endMs - firstTokenMs));
  }
  return Math.max(1, Math.round(Math.max(1, endMs - genStartMs)));
}

function readDecodeTokensPerSec(usage: unknown): number | null {
  if (!usage || typeof usage !== "object") return null;
  const extra = (usage as { extra?: unknown }).extra;
  if (!extra || typeof extra !== "object") return null;
  const val = (extra as { decode_tokens_per_s?: unknown }).decode_tokens_per_s;
  return typeof val === "number" && Number.isFinite(val) && val > 0 ? val : null;
}

export class WebGpuDriver {
  private engine: MLCEngineInterface | null = null;
  private worker: Worker | null = null;
  private loadedModel: string | null = null;
  private loadedContext: number | null = null;
  private queue: Promise<unknown> = Promise.resolve();
  private listeners = new Set<WebGpuStateListener>();
  private deps: Required<WebGpuDriverDeps>;

  constructor(deps: WebGpuDriverDeps = {}) {
    this.deps = {
      checkAdapter: deps.checkAdapter ?? checkWebGpuAdapter,
      createWorker:
        deps.createWorker ??
        (() =>
          new Worker(new URL("./webgpu.worker.ts", import.meta.url), {
            type: "module",
          })),
      createEngine:
        deps.createEngine ??
        (async (worker, model, opts, chatOpts) => {
          const webllm = await import("@mlc-ai/web-llm");
          return webllm.CreateWebWorkerMLCEngine(worker, model, opts, chatOpts);
        }),
      now:
        deps.now ??
        (() => (typeof performance !== "undefined" ? performance.now() : Date.now())),
    };
  }

  subscribe(listener: WebGpuStateListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  getLoadedModel(): string | null {
    return this.loadedModel;
  }

  private emitProgress(p: WebGpuProgress | null): void {
    for (const l of this.listeners) l.onProgress?.(p);
  }

  private emitLoadedModel(model: string | null): void {
    for (const l of this.listeners) l.onLoadedModelChange?.(model);
  }

  private emitClamped(notice: ContextClampNotice): void {
    for (const l of this.listeners) l.onContextClamped?.(notice);
  }

  private emitFailureRecovery(recovery: WebGpuFailureRecovery): void {
    for (const l of this.listeners) l.onFailureRecovery?.(recovery);
  }

  private emitSpeedMetrics(metrics: WebGpuSpeedMetrics): void {
    for (const l of this.listeners) l.onSpeedMetrics?.(metrics);
  }

  private resetBrokenWorker(): void {
    if (this.worker) {
      try {
        this.worker.terminate();
      } catch {
        // ignore terminate errors
      }
    }
    this.worker = null;
    this.engine = null;
    this.loadedModel = null;
    this.loadedContext = null;
    this.emitLoadedModel(null);
    this.emitProgress(null);
  }

  private handleDriverFailure(model: string, err: unknown, isInitFailure: boolean): void {
    const kind = classifyWebGpuError(err);
    if (kind === "oom_or_device_lost" || (isInitFailure && !this.engine)) {
      this.resetBrokenWorker();
    } else if (isInitFailure) {
      this.loadedModel = null;
      this.loadedContext = null;
      this.emitLoadedModel(null);
      this.emitProgress(null);
    }

    if (kind === "oom_or_device_lost" || kind === "storage_quota" || kind === "shader_unsupported") {
      const rawMsg =
        err instanceof Error
          ? err.message
          : typeof err === "string"
            ? err
            : "WebGPU model execution failed.";
      const message = rawMsg.replace(/\s+/g, " ").trim().slice(0, 240);
      this.emitFailureRecovery({
        model,
        kind,
        message,
        fallbackModel: kind === "shader_unsupported" ? null : recommendFallbackModel(model),
      });
    }
  }

  private async ensureEngine(
    model: string,
    requestedContext: number | null | undefined
  ): Promise<MLCEngineInterface> {
    const adapterCheck = await this.deps.checkAdapter();
    if (!adapterCheck.supported) {
      const err = new Error(adapterCheck.reason || "WebGPU is not supported in this browser.");
      this.handleDriverFailure(model, err, true);
      throw err;
    }

    const { effectiveContext, clamped } = clampWebGpuContext(requestedContext, model);
    if (clamped && requestedContext != null) {
      this.emitClamped({
        model,
        requestedContext,
        effectiveContext,
      });
    }

    if (this.engine && this.loadedModel === model && this.loadedContext === effectiveContext) {
      return this.engine;
    }

    if (!this.worker) {
      this.worker = this.deps.createWorker();
    }

    const chatOpts = effectiveContext === 4096 ? undefined : { context_window_size: effectiveContext };
    const initProgressCallback = (report: InitProgressReport) => {
      this.emitProgress({
        model,
        progress: report.progress ?? 0,
        text: report.text || "Preparing WebGPU model...",
      });
    };

    try {
      if (!this.engine) {
        this.emitProgress({ model, progress: 0, text: `Loading ${model}...` });
        this.engine = await this.deps.createEngine(
          this.worker,
          model,
          { initProgressCallback },
          chatOpts
        );
      } else {
        this.emitProgress({ model, progress: 0, text: `Switching WebGPU model to ${model}...` });
        try {
          await this.engine.unload();
        } catch {
          // Ignore unload failures on already-unloaded or stale engines before reloading.
        }
        this.engine.setInitProgressCallback(initProgressCallback);
        await this.engine.reload(model, chatOpts);
      }
      this.loadedModel = model;
      this.loadedContext = effectiveContext;
      this.emitLoadedModel(model);
      this.emitProgress(null);
      return this.engine;
    } catch (err) {
      this.handleDriverFailure(model, err, true);
      throw err;
    }
  }

  async preload(model: string, requestedContext?: number | null): Promise<void> {
    const task = this.queue.then(() => this.ensureEngine(model, requestedContext));
    this.queue = task.catch(() => {});
    await task;
  }

  async unload(): Promise<void> {
    const task = this.queue.then(async () => {
      if (this.engine) {
        try {
          await this.engine.unload();
        } catch {
          // ignore unload errors on lost GPU device
        }
      }
      this.loadedModel = null;
      this.loadedContext = null;
      this.emitLoadedModel(null);
      this.emitProgress(null);
    });
    this.queue = task.catch(() => {});
    return task;
  }

  run(
    req: RelayLlmRequest,
    onChunk: (delta: string) => void,
    signal?: AbortSignal
  ): Promise<RelayDriverResult> {
    const task = this.queue.then(() => this.execute(req, onChunk, signal));
    // Keep the queue alive even if one request rejects.
    this.queue = task.catch(() => {});
    return task;
  }

  private async execute(
    req: RelayLlmRequest,
    onChunk: (delta: string) => void,
    signal?: AbortSignal
  ): Promise<RelayDriverResult> {
    if (signal?.aborted) {
      throw new Error("Request aborted before execution.");
    }

    const engine = await this.ensureEngine(req.model, req.options.context_size);

    const onAbort = () => {
      try {
        engine.interruptGenerate();
      } catch {
        // ignore interrupt errors
      }
    };
    signal?.addEventListener("abort", onAbort, { once: true });

    try {
      let response_format: ResponseFormat | undefined;
      if (req.options.json_schema) {
        response_format = {
          type: "json_object",
          schema: JSON.stringify(req.options.json_schema),
        };
      } else if (req.options.json_mode) {
        response_format = { type: "json_object" };
      }

      const messages = req.messages.map((m) => ({
        role: (m.role === "system" || m.role === "user" || m.role === "assistant"
          ? m.role
          : "user") as "system" | "user" | "assistant",
        content: String(m.content ?? ""),
      }));

      // Start generation timing strictly after ensureEngine() so cold downloads/shader compiles never pollute tok/s.
      const genStartMs = this.deps.now();

      const webGpuSamplers = filterWebGpuSamplers(req.options.samplers, {
        maxTokens: req.options.max_tokens,
        longForm: req.options.long_form,
        samplerPreset: req.options.sampler_preset,
      });

      if (req.mode === "stream") {
        const chunks = await engine.chat.completions.create({
          messages,
          temperature: req.options.temperature,
          max_tokens: req.options.max_tokens,
          ...webGpuSamplers,
          stream: true,
          stream_options: { include_usage: true },
        });
        let fullContent = "";
        let finishReason: string | null = null;
        let firstTokenMs: number | null = null;
        let promptTokens: number | null = null;
        let completionTokens: number | null = null;
        let decodeTokensPerSec: number | null = null;

        for await (const chunk of chunks) {
          if (signal?.aborted) break;
          const choice = chunk.choices?.[0];
          const delta = choice?.delta?.content;
          if (typeof delta === "string" && delta.length > 0) {
            if (firstTokenMs === null) {
              firstTokenMs = this.deps.now();
            }
            fullContent += delta;
            onChunk(delta);
          }
          if (choice?.finish_reason) {
            finishReason = choice.finish_reason;
          }
          if (chunk.usage) {
            if (typeof chunk.usage.prompt_tokens === "number") {
              promptTokens = chunk.usage.prompt_tokens;
            }
            if (typeof chunk.usage.completion_tokens === "number") {
              completionTokens = chunk.usage.completion_tokens;
            }
            const tps = readDecodeTokensPerSec(chunk.usage);
            if (tps !== null) {
              decodeTokensPerSec = tps;
            }
          }
        }

        const endMs = this.deps.now();
        const evalDurationMs = deriveWebGpuEvalDurationMs({
          completionTokens,
          decodeTokensPerSec,
          firstTokenMs,
          genStartMs,
          endMs,
        });

        const isGrammarConstrained = Boolean(req.options.json_schema || req.options.json_mode);
        const hasDecodeTiming = decodeTokensPerSec !== null || firstTokenMs !== null;
        if (!signal?.aborted && !isGrammarConstrained && hasDecodeTiming) {
          const tokensPerSec =
            completionTokens !== null && evalDurationMs > 0
              ? completionTokens / (evalDurationMs / 1000)
              : null;
          this.emitSpeedMetrics({
            model: req.model,
            promptTokens,
            completionTokens,
            evalDurationMs,
            tokensPerSec,
          });
        }

        return {
          content: fullContent,
          done_reason: finishReason,
          prompt_tokens: promptTokens,
          completion_tokens: completionTokens,
          eval_duration_ms: evalDurationMs,
        };
      }

      const completion = await engine.chat.completions.create({
        messages,
        temperature: req.options.temperature,
        max_tokens: req.options.max_tokens,
        ...webGpuSamplers,
        stream: false,
        response_format,
      });
      const endMs = this.deps.now();
      const choice = completion.choices?.[0];
      const promptTokens =
        typeof completion.usage?.prompt_tokens === "number"
          ? completion.usage.prompt_tokens
          : null;
      const completionTokens =
        typeof completion.usage?.completion_tokens === "number"
          ? completion.usage.completion_tokens
          : null;
      const decodeTokensPerSec = readDecodeTokensPerSec(completion.usage);
      const evalDurationMs = deriveWebGpuEvalDurationMs({
        completionTokens,
        decodeTokensPerSec,
        firstTokenMs: null,
        genStartMs,
        endMs,
      });

      const isGrammarConstrained = Boolean(req.options.json_schema || req.options.json_mode);
      const hasDecodeTiming = decodeTokensPerSec !== null;
      if (!signal?.aborted && !isGrammarConstrained && hasDecodeTiming) {
        const tokensPerSec =
          completionTokens !== null && evalDurationMs > 0
            ? completionTokens / (evalDurationMs / 1000)
            : null;
        this.emitSpeedMetrics({
          model: req.model,
          promptTokens,
          completionTokens,
          evalDurationMs,
          tokensPerSec,
        });
      }

      return {
        content: choice?.message?.content || "",
        done_reason: choice?.finish_reason || null,
        prompt_tokens: promptTokens,
        completion_tokens: completionTokens,
        eval_duration_ms: evalDurationMs,
      };
    } catch (err) {
      if (!signal?.aborted) {
        this.handleDriverFailure(req.model, err, false);
      }
      throw err;
    } finally {
      signal?.removeEventListener("abort", onAbort);
    }
  }
}

export const webGpuDriver = new WebGpuDriver();
