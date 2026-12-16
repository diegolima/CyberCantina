import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, streamPovReplay } from "../../../api";
import type { CampaignStateBundle, PovReplayScope } from "../../../types";

export type PovReplayStatus =
  | "idle"
  | "streaming"
  | "paused"
  | "completed"
  | "error";

export interface PovReplayStartOptions {
  scope?: PovReplayScope;
  recentLimit?: number;
  beforeTurnId?: string | null;
  bundleOverride?: CampaignStateBundle;
}

export interface PovReplayController {
  status: PovReplayStatus;
  scope: PovReplayScope;
  completed: number;
  total: number;
  currentTurnDepth: number | null;
  error: string | null;
  isUpdatingMode: boolean;
  startReplay: (opts?: PovReplayStartOptions) => Promise<void>;
  pauseReplay: () => void;
  resumeReplay: () => Promise<void>;
  switchToPovCut: () => Promise<void>;
  switchToReplayNow: (scope?: PovReplayScope) => Promise<void>;
  dismissReplayBanner: () => void;
}

function isAbortError(err: unknown): boolean {
  return (
    typeof err === "object" &&
    err !== null &&
    "name" in err &&
    (err as { name?: string }).name === "AbortError"
  );
}

export interface UsePovReplayStateOptions {
  campaignId: string;
  bundle?: CampaignStateBundle | null;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function usePovReplayState({
  campaignId,
  bundle = null,
  onCampaignBundleChange,
}: UsePovReplayStateOptions): PovReplayController {
  const [status, setStatus] = useState<PovReplayStatus>("idle");
  const [scope, setScope] = useState<PovReplayScope>("recent_window");
  const [completed, setCompleted] = useState(0);
  const [total, setTotal] = useState(0);
  const [currentTurnDepth, setCurrentTurnDepth] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isUpdatingMode, setIsUpdatingMode] = useState(false);

  const campaignIdRef = useRef(campaignId);
  campaignIdRef.current = campaignId;
  const bundleRef = useRef<CampaignStateBundle | null>(bundle);
  if (bundle !== null) {
    bundleRef.current = bundle;
  }
  const onBundleChangeRef = useRef(onCampaignBundleChange);
  onBundleChangeRef.current = onCampaignBundleChange;

  const abortRef = useRef<AbortController | null>(null);
  const lastParamsRef = useRef<{
    scope: PovReplayScope;
    recentLimit: number;
    beforeTurnId: string | null;
  }>({
    scope: "recent_window",
    recentLimit: 20,
    beforeTurnId: null,
  });

  const abortActiveStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  useEffect(() => {
    abortActiveStream();
    setStatus("idle");
    setScope("recent_window");
    setCompleted(0);
    setTotal(0);
    setCurrentTurnDepth(null);
    setError(null);
    setIsUpdatingMode(false);
  }, [campaignId, abortActiveStream]);

  useEffect(() => () => abortActiveStream(), [abortActiveStream]);

  const startReplay = useCallback(
    async (opts: PovReplayStartOptions = {}) => {
      const targetCampaignId = campaignIdRef.current;
      if (!targetCampaignId) return;

      const nextScope = opts.scope ?? "recent_window";
      const recentLimit = opts.recentLimit ?? 20;
      const beforeTurnId = opts.beforeTurnId ?? null;
      if (opts.bundleOverride) {
        bundleRef.current = opts.bundleOverride;
      }

      abortActiveStream();
      lastParamsRef.current = {
        scope: nextScope,
        recentLimit,
        beforeTurnId,
      };

      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setScope(nextScope);
      setStatus("streaming");
      setCompleted(0);
      setTotal(0);
      setCurrentTurnDepth(null);
      setError(null);

      let terminalEventSeen = false;
      try {
        await streamPovReplay(
          targetCampaignId,
          {
            scope: nextScope,
            recent_limit: recentLimit,
            before_turn_id: beforeTurnId,
          },
          {
            onStart: (ev) => {
              if (ctrl.signal.aborted || campaignIdRef.current !== targetCampaignId) {
                return;
              }
              setTotal(ev.total);
              setCompleted(0);
            },
            onTurnCommitted: (ev) => {
              if (ctrl.signal.aborted || campaignIdRef.current !== targetCampaignId) {
                return;
              }
              setCompleted(ev.completed);
              setTotal(ev.total);
              setCurrentTurnDepth(ev.depth_index);
              const curr = bundleRef.current;
              if (curr && curr.campaign.id === targetCampaignId) {
                const updated: CampaignStateBundle = {
                  ...curr,
                  pov_views_by_turn_id: {
                    ...(curr.pov_views_by_turn_id ?? {}),
                    [ev.turn_id]: ev.view,
                  },
                };
                bundleRef.current = updated;
                onBundleChangeRef.current?.(updated);
              }
            },
            onComplete: (ev) => {
              if (ctrl.signal.aborted || campaignIdRef.current !== targetCampaignId) {
                return;
              }
              terminalEventSeen = true;
              setCompleted(ev.completed);
              setTotal(ev.total);
              setCurrentTurnDepth(null);
              setStatus("completed");
            },
            onError: (ev) => {
              if (ctrl.signal.aborted || campaignIdRef.current !== targetCampaignId) {
                return;
              }
              terminalEventSeen = true;
              setCompleted(ev.completed);
              setTotal(ev.total);
              setError(ev.detail || "Failed to rewrite witnessed turns.");
              setStatus("error");
            },
          },
          ctrl.signal
        );
        if (
          !terminalEventSeen &&
          !ctrl.signal.aborted &&
          campaignIdRef.current === targetCampaignId
        ) {
          setError("POV rewrite stream ended unexpectedly before completion.");
          setStatus("error");
        }
      } catch (err: unknown) {
        if (ctrl.signal.aborted || isAbortError(err)) {
          return;
        }
        if (campaignIdRef.current !== targetCampaignId) return;
        setError(
          err instanceof Error ? err.message : "Failed to rewrite witnessed turns."
        );
        setStatus("error");
      } finally {
        if (abortRef.current === ctrl) {
          abortRef.current = null;
        }
      }
    },
    [abortActiveStream]
  );

  const pauseReplay = useCallback(() => {
    abortActiveStream();
    setStatus("paused");
  }, [abortActiveStream]);

  const resumeReplay = useCallback(async () => {
    await startReplay(lastParamsRef.current);
  }, [startReplay]);

  const switchToPovCut = useCallback(async () => {
    const targetCampaignId = campaignIdRef.current;
    if (!targetCampaignId) return;
    abortActiveStream();
    setIsUpdatingMode(true);
    setError(null);
    try {
      const updated = await api.updateCampaignPovReplayMode(targetCampaignId, {
        replay_mode: "cut",
      });
      if (campaignIdRef.current !== targetCampaignId) return;
      bundleRef.current = updated;
      onBundleChangeRef.current?.(updated);
      setStatus("idle");
      setCurrentTurnDepth(null);
    } catch (err: unknown) {
      if (campaignIdRef.current !== targetCampaignId) return;
      setError(
        err instanceof Error ? err.message : "Failed to switch back to POV Cut."
      );
      setStatus("error");
    } finally {
      if (campaignIdRef.current === targetCampaignId) {
        setIsUpdatingMode(false);
      }
    }
  }, [abortActiveStream]);

  const switchToReplayNow = useCallback(
    async (targetScope: PovReplayScope = "recent_window") => {
      const targetCampaignId = campaignIdRef.current;
      if (!targetCampaignId) return;
      setIsUpdatingMode(true);
      setError(null);
      try {
        const updated = await api.updateCampaignPovReplayMode(targetCampaignId, {
          replay_mode: "replay",
        });
        if (campaignIdRef.current !== targetCampaignId) return;
        bundleRef.current = updated;
        onBundleChangeRef.current?.(updated);
        setIsUpdatingMode(false);
        await startReplay({
          scope: targetScope,
          recentLimit: 20,
          bundleOverride: updated,
        });
      } catch (err: unknown) {
        if (campaignIdRef.current !== targetCampaignId) return;
        setIsUpdatingMode(false);
        setError(
          err instanceof Error ? err.message : "Failed to enable POV Replay."
        );
        setStatus("error");
      }
    },
    [startReplay]
  );

  const dismissReplayBanner = useCallback(() => {
    if (status === "streaming") return;
    setStatus("idle");
    setError(null);
    setCurrentTurnDepth(null);
  }, [status]);

  return useMemo(
    () => ({
      status,
      scope,
      completed,
      total,
      currentTurnDepth,
      error,
      isUpdatingMode,
      startReplay,
      pauseReplay,
      resumeReplay,
      switchToPovCut,
      switchToReplayNow,
      dismissReplayBanner,
    }),
    [
      status,
      scope,
      completed,
      total,
      currentTurnDepth,
      error,
      isUpdatingMode,
      startReplay,
      pauseReplay,
      resumeReplay,
      switchToPovCut,
      switchToReplayNow,
      dismissReplayBanner,
    ]
  );
}
