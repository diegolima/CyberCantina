import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { ChapterStreamCallbacks } from "../../api/chapters";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  ChapterGeneratePayload,
  PendingChapterStreamRequest,
  TurnRoutingDecision,
} from "../../types";

export interface ChapterStreamPhaseEvent {
  phase?: string;
  chunk_index?: number;
  chunk_total?: number;
  detail?: string;
}

export interface ChapterStreamRunnerDeps {
  streamCampaignChapterGeneration: (
    campaignId: string,
    chapterId: string,
    payload: ChapterGeneratePayload,
    callbacks: ChapterStreamCallbacks,
    signal?: AbortSignal
  ) => Promise<void>;
  getCampaignState: (campaignId: string) => Promise<CampaignStateBundle>;
  isMounted: () => boolean;
  onStart: (chapterId: string) => void;
  onPhase: (phase: ChapterStreamPhaseEvent) => void;
  onRouting: (decision: TurnRoutingDecision) => void;
  onToken: (delta: string) => void;
  onMetadata: (meta: { title: string; summary: string }) => void;
  onDone: (data: {
    chapter_id: string;
    bundle: CampaignStateBundle;
    chapter?: CampaignChapterRecord;
  }) => void;
  onError: (detail: string) => void;
  onBundleRefresh: (bundle: CampaignStateBundle) => void;
  onStreamFinished: () => void;
}

export interface ChapterStreamRunner {
  start: (campaignId: string, req: PendingChapterStreamRequest) => Promise<void>;
  stop: () => void;
  abortOnUnmount: () => void;
}

/**
 * Create an abort-safe SSE chapter stream runner that ignores stale `AbortError`
 * callbacks from superseded streams (e.g. React StrictMode double-effect or rapid restarts).
 */
export function createChapterStreamRunner(
  deps: ChapterStreamRunnerDeps
): ChapterStreamRunner {
  let activeController: AbortController | null = null;

  const start = async (
    campaignId: string,
    req: PendingChapterStreamRequest
  ): Promise<void> => {
    activeController?.abort();
    const ctrl = new AbortController();
    activeController = ctrl;
    const isCurrent = () => activeController === ctrl;

    deps.onStart(req.chapterId);

    try {
      await deps.streamCampaignChapterGeneration(
        campaignId,
        req.chapterId,
        {
          pov_mode: req.povMode,
          length_preset: req.lengthPreset,
          steering_note: req.steeringNote,
          keep_existing_title: req.keepExistingTitle,
          overwrite_user_edits: req.overwriteUserEdits,
          routing_mode: req.routingMode ?? "auto",
          routing_rule_id: req.routingRuleId ?? null,
        },
        {
          onPhase: (phase) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onPhase(phase);
          },
          onRouting: (decision) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onRouting(decision);
          },
          onToken: (delta) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onToken(delta);
          },
          onMetadata: (meta) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onMetadata(meta);
          },
          onDone: (data) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onDone(data);
          },
          onError: (detail) => {
            if (!isCurrent() || !deps.isMounted()) return;
            deps.onError(detail);
          },
        },
        ctrl.signal
      );
    } catch (err) {
      if (!isCurrent()) return;
      if ((err as Error)?.name === "AbortError") {
        if (!deps.isMounted()) return;
        try {
          const fresh = await deps.getCampaignState(campaignId);
          if (isCurrent() && deps.isMounted()) {
            deps.onBundleRefresh(fresh);
          }
        } catch {
          // ignore refresh failure after abort
        }
      } else if (deps.isMounted()) {
        deps.onError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (activeController === ctrl) {
        activeController = null;
        if (deps.isMounted()) {
          deps.onStreamFinished();
        }
      }
    }
  };

  const stop = () => {
    activeController?.abort();
  };

  const abortOnUnmount = () => {
    const ctrl = activeController;
    activeController = null;
    ctrl?.abort();
  };

  return { start, stop, abortOnUnmount };
}

/**
 * Defer pending-stream consumption to a macrotask so React StrictMode's
 * synchronous mount-cleanup-mount cycle cancels the first timer before any fetch fires.
 */
export function schedulePendingChapterStream(
  req: PendingChapterStreamRequest,
  onFire: (req: PendingChapterStreamRequest) => void
): () => void {
  let cancelled = false;
  const timerId: ReturnType<typeof setTimeout> = globalThis.setTimeout(() => {
    if (cancelled) return;
    onFire(req);
  }, 0);
  return () => {
    cancelled = true;
    globalThis.clearTimeout(timerId);
  };
}

export interface UseChapterGenerationStreamParams {
  campaignId: string;
  pendingStreamRequest: PendingChapterStreamRequest | null;
  onSelectChapterId: (chapterId: string | null) => void;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onClearPendingStreamRequest?: () => void;
  onBeforeStreamStart?: () => void;
  onChapterGenerated?: (chapter: CampaignChapterRecord) => void;
  onStreamError?: (detail: string) => void;
}

export interface UseChapterGenerationStreamResult {
  streamingChapterId: string | null;
  streamPhaseText: string;
  streamProse: string;
  streamTitle: string;
  streamSummary: string;
  streamRouting: TurnRoutingDecision | null;
  startGenerationStream: (req: PendingChapterStreamRequest) => Promise<void>;
  handleStopStream: () => void;
}

/**
 * Manage live SSE chapter novelization state and pending close-chapter auto-start.
 */
export function useChapterGenerationStream({
  campaignId,
  pendingStreamRequest,
  onSelectChapterId,
  onCampaignBundleChange,
  onClearPendingStreamRequest,
  onBeforeStreamStart,
  onChapterGenerated,
  onStreamError,
}: UseChapterGenerationStreamParams): UseChapterGenerationStreamResult {
  const [streamingChapterId, setStreamingChapterId] = useState<string | null>(
    () => pendingStreamRequest?.chapterId ?? null
  );
  const [streamPhaseText, setStreamPhaseText] = useState<string>(() =>
    pendingStreamRequest ? "Preparing chapter transcript..." : ""
  );
  const [streamProse, setStreamProse] = useState<string>("");
  const [streamTitle, setStreamTitle] = useState<string>("");
  const [streamSummary, setStreamSummary] = useState<string>("");
  const [streamRouting, setStreamRouting] =
    useState<TurnRoutingDecision | null>(null);

  const mountedRef = useRef(true);
  const campaignIdRef = useRef(campaignId);
  const onSelectChapterIdRef = useRef(onSelectChapterId);
  const onCampaignBundleChangeRef = useRef(onCampaignBundleChange);
  const onClearPendingStreamRequestRef = useRef(onClearPendingStreamRequest);
  const onBeforeStreamStartRef = useRef(onBeforeStreamStart);
  const onChapterGeneratedRef = useRef(onChapterGenerated);
  const onStreamErrorRef = useRef(onStreamError);

  campaignIdRef.current = campaignId;
  onSelectChapterIdRef.current = onSelectChapterId;
  onCampaignBundleChangeRef.current = onCampaignBundleChange;
  onClearPendingStreamRequestRef.current = onClearPendingStreamRequest;
  onBeforeStreamStartRef.current = onBeforeStreamStart;
  onChapterGeneratedRef.current = onChapterGenerated;
  onStreamErrorRef.current = onStreamError;

  const prepareStreamingUi = useCallback((chapterId: string) => {
    onBeforeStreamStartRef.current?.();
    setStreamingChapterId(chapterId);
    setStreamPhaseText("Preparing chapter transcript...");
    setStreamProse("");
    setStreamTitle("");
    setStreamSummary("");
    setStreamRouting(null);
  }, []);

  const runnerRef = useRef<ChapterStreamRunner | null>(null);
  if (!runnerRef.current) {
    runnerRef.current = createChapterStreamRunner({
      streamCampaignChapterGeneration: api.streamCampaignChapterGeneration,
      getCampaignState: api.getCampaignState,
      isMounted: () => mountedRef.current,
      onStart: (chapterId) => {
        if (!mountedRef.current) return;
        prepareStreamingUi(chapterId);
      },
      onPhase: (p) => {
        if (p.detail) setStreamPhaseText(p.detail);
      },
      onRouting: (decision) => {
        setStreamRouting(decision);
      },
      onToken: (delta) => {
        setStreamProse((prev) => prev + delta);
      },
      onMetadata: (meta) => {
        if (meta.title) setStreamTitle(meta.title);
        if (meta.summary) setStreamSummary(meta.summary);
      },
      onDone: (data) => {
        if (data.chapter) {
          onChapterGeneratedRef.current?.(data.chapter);
        }
        onCampaignBundleChangeRef.current?.(data.bundle);
        onSelectChapterIdRef.current(data.chapter_id);
        setStreamingChapterId(null);
      },
      onError: (detail) => {
        onStreamErrorRef.current?.(detail);
        setStreamingChapterId(null);
      },
      onBundleRefresh: (fresh) => {
        onCampaignBundleChangeRef.current?.(fresh);
      },
      onStreamFinished: () => {
        setStreamingChapterId(null);
      },
    });
  }

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      runnerRef.current?.abortOnUnmount();
    };
  }, []);

  const startGenerationStream = useCallback(
    async (req: PendingChapterStreamRequest) => {
      await runnerRef.current?.start(campaignIdRef.current, req);
    },
    []
  );

  const handleStopStream = useCallback(() => {
    runnerRef.current?.stop();
  }, []);

  useEffect(() => {
    if (!pendingStreamRequest) return;
    onSelectChapterIdRef.current(pendingStreamRequest.chapterId);
    prepareStreamingUi(pendingStreamRequest.chapterId);
    return schedulePendingChapterStream(pendingStreamRequest, (req) => {
      if (!mountedRef.current) return;
      onClearPendingStreamRequestRef.current?.();
      void runnerRef.current?.start(campaignIdRef.current, req);
    });
  }, [pendingStreamRequest, prepareStreamingUi]);

  return {
    streamingChapterId,
    streamPhaseText,
    streamProse,
    streamTitle,
    streamSummary,
    streamRouting,
    startGenerationStream,
    handleStopStream,
  };
}
