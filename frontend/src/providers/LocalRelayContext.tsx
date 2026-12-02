import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, getRelayTabId, getStoredSessionToken } from "../api";
import {
  getProviderCredential,
  pruneMissingProviderCredentials,
} from "../local/credentialVault";
import { runBrowserOllamaChat, probeBrowserOllama } from "../local/ollamaDriver";
import {
  probeRemoteProvider,
  RemoteDriverError,
  RemoteProviderDriverType,
  runRemoteProviderChat,
} from "../local/remoteProviderDriver";
import {
  ContextClampNotice,
  extractCostUsd,
  RelayLlmRequest,
  RelayProbeRequest,
  WebGpuCapabilities,
  WebGpuFailureRecovery,
  WebGpuProgress,
  WebGpuSpeedNudge,
} from "../local/types";
import {
  LOW_TIER_WEBGPU_MODEL,
  WebGpuSpeedSample,
  checkWebGpuAdapter,
  evaluateWebGpuSpeedNudge,
  mapWebGpuRelayErrorCode,
  probeCachedWebGpuModels,
  probeWebGpuCapabilities,
  recordWebGpuSpeedSample,
} from "../local/webgpuCapabilities";
import {
  DEFAULT_WEBGPU_MODEL,
  getWebGpuModelInfos,
  getWebGpuModelSpec,
} from "../local/webgpuCatalog";
import { webGpuDriver } from "../local/webgpuDriver";
import { LLMProvider, UserProfile } from "../types";

export type RelayWsState = "idle" | "connecting" | "connected" | "reconnecting";

export interface EffectiveActorModelRef {
  providerId?: string | null;
  model?: string;
  contextSize?: number | null;
}

export interface LocalRelayContextValue {
  currentUserId: string | null;
  wsState: RelayWsState;
  hasBrowserProviders: boolean;
  allProviders: LLMProvider[];
  browserProviders: LLMProvider[];
  activeJobs: number;
  webgpuSupported: boolean | null;
  webgpuError: string | null;
  webgpuCapabilities: WebGpuCapabilities | null;
  cachedWebGpuModels: ReadonlySet<string>;
  cachedWebGpuModelsLoaded: boolean;
  refreshWebGpuCacheStatus: () => Promise<void>;
  webgpuLoadedModel: string | null;
  webgpuProgress: WebGpuProgress | null;
  clampNotice: ContextClampNotice | null;
  dismissClampNotice: () => void;
  webgpuFailureRecovery: WebGpuFailureRecovery | null;
  dismissFailureRecovery: () => void;
  webgpuSpeedNudge: WebGpuSpeedNudge | null;
  dismissSpeedNudge: () => void;
  webgpuAutoDowngradedFrom: string | null;
  dismissAutoDowngradeNotice: () => void;
  canEditWebGpuModel: boolean;
  switchWebGpuModel: (
    nextModel: string,
    opts?: { targetContextSize?: number }
  ) => Promise<void>;
  preloadWebGpu: (model: string, contextSize?: number | null) => Promise<void>;
  unloadWebGpu: () => Promise<void>;
  refreshProviders: () => Promise<void>;
  ensureConnected: () => void;
}

export const LocalRelayContext = createContext<LocalRelayContextValue | null>(null);

export function useLocalRelay(): LocalRelayContextValue {
  const ctx = useContext(LocalRelayContext);
  if (!ctx) {
    throw new Error("useLocalRelay must be used inside <LocalRelayProvider>.");
  }
  return ctx;
}

export function useOptionalLocalRelay(): LocalRelayContextValue | null {
  return useContext(LocalRelayContext);
}

function buildWsUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const tabId = encodeURIComponent(getRelayTabId());
  return `${proto}//${window.location.host}/api/local-relay/ws?tab_id=${tabId}`;
}

function speedNudgeDismissKey(userId: string | null, model: string): string {
  return `cantina_webgpu_speed_nudge_dismissed_v1:${userId ?? "anon"}:${model}`;
}

function lowTierHandledKey(userId: string | null): string {
  return userId
    ? `cantina_webgpu_low_tier_handled_v1:${userId}`
    : "cantina_webgpu_low_tier_handled_v1";
}

function readStorageFlag(key: string): boolean {
  try {
    return typeof localStorage !== "undefined" && localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function writeStorageFlag(key: string): void {
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(key, "1");
    }
  } catch {
    // ignore storage errors
  }
}

export interface LocalRelayToastStackProps {
  webgpuProgress: WebGpuProgress | null;
  clampNotice: ContextClampNotice | null;
  onDismissClamp: () => void;
  webgpuFailureRecovery: WebGpuFailureRecovery | null;
  onDismissRecovery: () => void;
  webgpuSpeedNudge: WebGpuSpeedNudge | null;
  onDismissSpeedNudge: () => void;
  canEditWebGpuModel: boolean;
  onSwitchWebGpuModel?: (
    nextModel: string,
    opts?: { targetContextSize?: number }
  ) => Promise<void>;
}

export const LocalRelayToastStack: React.FC<LocalRelayToastStackProps> = ({
  webgpuProgress,
  clampNotice,
  onDismissClamp,
  webgpuFailureRecovery,
  onDismissRecovery,
  webgpuSpeedNudge,
  onDismissSpeedNudge,
  canEditWebGpuModel,
  onSwitchWebGpuModel,
}) => {
  const [switching, setSwitching] = useState(false);
  const [switchError, setSwitchError] = useState<string | null>(null);

  useEffect(() => {
    setSwitchError(null);
  }, [webgpuFailureRecovery, webgpuSpeedNudge]);

  if (!webgpuProgress && !clampNotice && !webgpuFailureRecovery && !webgpuSpeedNudge) {
    return null;
  }

  const handleToastSwitch = async (nextModel: string, targetContextSize: number) => {
    if (!onSwitchWebGpuModel || switching) return;
    setSwitching(true);
    setSwitchError(null);
    try {
      await onSwitchWebGpuModel(nextModel, { targetContextSize });
    } catch (err) {
      setSwitchError(
        err instanceof Error ? err.message : "Failed to switch WebGPU model."
      );
    } finally {
      setSwitching(false);
    }
  };

  const fallbackSpec = webgpuFailureRecovery?.fallbackModel
    ? getWebGpuModelSpec(webgpuFailureRecovery.fallbackModel)
    : undefined;
  const nudgeTargetSpec = webgpuSpeedNudge
    ? getWebGpuModelSpec(webgpuSpeedNudge.targetModel)
    : undefined;

  return (
    <div className="local-relay-toast-stack" role="status" aria-live="polite">
      {webgpuProgress && (
        <div className="local-relay-toast local-relay-toast--progress">
          <div className="local-relay-toast-title">
            Loading WebGPU Model · {Math.round(webgpuProgress.progress * 100)}%
          </div>
          <div className="local-relay-toast-sub">{webgpuProgress.text}</div>
          <div className="local-relay-progress-bar">
            <div
              className="local-relay-progress-fill"
              style={{
                width: `${Math.min(100, Math.max(2, Math.round(webgpuProgress.progress * 100)))}%`,
              }}
            />
          </div>
        </div>
      )}
      {clampNotice && (
        <div className="local-relay-toast local-relay-toast--warn">
          <div className="local-relay-toast-row">
            <div className="local-relay-toast-title">WebGPU Context Clamped</div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ padding: "1px 6px", fontSize: "0.7rem" }}
              onClick={onDismissClamp}
            >
              Dismiss
            </button>
          </div>
          <div className="local-relay-toast-sub">
            <strong>{clampNotice.model}</strong> was capped from {clampNotice.requestedContext} to{" "}
            {clampNotice.effectiveContext} tokens to fit browser VRAM limits.
          </div>
        </div>
      )}
      {webgpuFailureRecovery && (
        <div className="local-relay-toast local-relay-toast--error" role="alert">
          <div className="local-relay-toast-row">
            <div className="local-relay-toast-title">
              {webgpuFailureRecovery.kind === "storage_quota"
                ? "Browser Cache Quota Exceeded"
                : webgpuFailureRecovery.kind === "shader_unsupported"
                  ? "WebGPU Feature Unsupported"
                  : "WebGPU Out of Memory / Device Lost"}
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ padding: "1px 6px", fontSize: "0.7rem" }}
              onClick={onDismissRecovery}
            >
              Dismiss
            </button>
          </div>
          <div className="local-relay-toast-sub">
            <strong>{getWebGpuModelSpec(webgpuFailureRecovery.model)?.label ?? webgpuFailureRecovery.model}</strong>{" "}
            could not finish on this GPU ({webgpuFailureRecovery.message}).
            {!webgpuFailureRecovery.fallbackModel &&
              " Consider switching to Local Ollama or a cloud provider in Profile > Models."}
          </div>
          {switchError && <div className="local-relay-toast-error">{switchError}</div>}
          {webgpuFailureRecovery.fallbackModel && canEditWebGpuModel && onSwitchWebGpuModel && (
            <div className="local-relay-toast-actions">
              <button
                type="button"
                className="btn btn-amber btn-sm"
                disabled={switching}
                onClick={() =>
                  void handleToastSwitch(
                    webgpuFailureRecovery.fallbackModel!,
                    fallbackSpec?.maxContextTokens ?? 4096
                  )
                }
              >
                {switching
                  ? "Switching…"
                  : `Switch to ${fallbackSpec?.label ?? webgpuFailureRecovery.fallbackModel}`}
              </button>
            </div>
          )}
        </div>
      )}
      {webgpuSpeedNudge && !webgpuFailureRecovery && (
        <div className="local-relay-toast local-relay-toast--nudge">
          <div className="local-relay-toast-row">
            <div className="local-relay-toast-title">
              {webgpuSpeedNudge.direction === "upgrade"
                ? "Faster WebGPU Upgrade Available"
                : "WebGPU Speed Tip"}
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ padding: "1px 6px", fontSize: "0.7rem" }}
              onClick={onDismissSpeedNudge}
            >
              Dismiss
            </button>
          </div>
          <div className="local-relay-toast-sub">{webgpuSpeedNudge.reason}</div>
          {switchError && <div className="local-relay-toast-error">{switchError}</div>}
          {canEditWebGpuModel && onSwitchWebGpuModel && (
            <div className="local-relay-toast-actions">
              <button
                type="button"
                className="btn btn-amber btn-sm"
                disabled={switching}
                onClick={() =>
                  void handleToastSwitch(
                    webgpuSpeedNudge.targetModel,
                    webgpuSpeedNudge.targetContextSize
                  )
                }
              >
                {switching
                  ? "Switching…"
                  : `Switch to ${nudgeTargetSpec?.label ?? webgpuSpeedNudge.targetModel}`}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export const LocalRelayProvider: React.FC<{
  currentUser: UserProfile | null;
  effectiveActorModel?: EffectiveActorModelRef | null;
  canEditWebGpuModel?: boolean;
  onSwitchWebGpuModel?: (
    nextModel: string,
    opts?: { targetContextSize?: number }
  ) => Promise<void>;
  children: React.ReactNode;
}> = ({
  currentUser,
  effectiveActorModel = null,
  canEditWebGpuModel = false,
  onSwitchWebGpuModel,
  children,
}) => {
  const [allProviders, setAllProviders] = useState<LLMProvider[]>([]);
  const [browserProviders, setBrowserProviders] = useState<LLMProvider[]>([]);
  const [forceConnect, setForceConnect] = useState(false);
  const [wsState, setWsState] = useState<RelayWsState>("idle");
  const [activeJobs, setActiveJobs] = useState(0);
  const [webgpuSupported, setWebgpuSupported] = useState<boolean | null>(null);
  const [webgpuError, setWebgpuError] = useState<string | null>(null);
  const [webgpuCapabilities, setWebgpuCapabilities] = useState<WebGpuCapabilities | null>(null);
  const [cachedWebGpuModels, setCachedWebGpuModels] = useState<Set<string>>(() => new Set());
  const [cachedWebGpuModelsLoaded, setCachedWebGpuModelsLoaded] = useState(false);
  const [webgpuLoadedModel, setWebgpuLoadedModel] = useState<string | null>(() =>
    webGpuDriver.getLoadedModel()
  );
  const [webgpuProgress, setWebgpuProgress] = useState<WebGpuProgress | null>(null);
  const [clampNotice, setClampNotice] = useState<ContextClampNotice | null>(null);
  const [webgpuFailureRecovery, setWebgpuFailureRecovery] = useState<WebGpuFailureRecovery | null>(
    null
  );
  const [webgpuSpeedNudge, setWebgpuSpeedNudge] = useState<WebGpuSpeedNudge | null>(null);
  const [webgpuAutoDowngradedFrom, setWebgpuAutoDowngradedFrom] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const inflightRef = useRef<Map<string, AbortController>>(new Map());
  const mountedRef = useRef(true);
  const webgpuCapRef = useRef<{
    supported: boolean;
    reason?: string;
    capabilities?: WebGpuCapabilities;
  }>({ supported: false });
  const allProvidersRef = useRef<LLMProvider[]>([]);
  allProvidersRef.current = allProviders;
  const activeJobsRef = useRef(0);
  activeJobsRef.current = activeJobs;
  const canEditWebGpuModelRef = useRef(canEditWebGpuModel);
  canEditWebGpuModelRef.current = canEditWebGpuModel;
  const activeUserIdRef = useRef<string | null>(currentUser?.id ?? null);
  activeUserIdRef.current = currentUser?.id ?? null;
  const effectiveActorModelRef = useRef<EffectiveActorModelRef | null>(effectiveActorModel);
  effectiveActorModelRef.current = effectiveActorModel;
  const speedSamplesRef = useRef<Map<string, WebGpuSpeedSample[]>>(new Map());
  const autoDowngradeAttemptedRef = useRef<Set<string>>(new Set());

  const hasBrowserProviders = allProviders.some(
    (p) =>
      p.is_enabled &&
      p.usable &&
      (p.type === "browser_ollama" ||
        p.type === "webgpu" ||
        p.credential_storage === "browser")
  );
  const hasWebGpuProvider = allProviders.some((p) => p.type === "webgpu");
  const shouldConnect = Boolean(currentUser && (hasBrowserProviders || forceConnect));

  const refreshProviders = useCallback(async () => {
    if (!currentUser) {
      setAllProviders([]);
      setBrowserProviders([]);
      return;
    }
    try {
      const list = await api.listProviders();
      if (!mountedRef.current) return;
      pruneMissingProviderCredentials(
        currentUser.id,
        new Set(list.map((p) => p.id))
      );
      setAllProviders(list);
      allProvidersRef.current = list;
      setBrowserProviders(
        list.filter((p) => p.type === "browser_ollama" || p.type === "webgpu")
      );
    } catch {
      // ignore transient provider fetch errors
    }
  }, [currentUser]);

  const refreshWebGpuCacheStatus = useCallback(async () => {
    try {
      const { cached, ok } = await probeCachedWebGpuModels();
      if (!mountedRef.current) return;
      if (ok) {
        setCachedWebGpuModels(cached);
        setCachedWebGpuModelsLoaded(true);
      }
    } catch {
      // Leave cachedWebGpuModelsLoaded unchanged if cache inspection fails.
    }
  }, []);

  const ensureConnected = useCallback(() => {
    setForceConnect(true);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    void refreshProviders();
  }, [refreshProviders]);

  useEffect(() => {
    let cancelled = false;
    void probeWebGpuCapabilities().then((caps) => {
      if (cancelled || !mountedRef.current) return;
      webgpuCapRef.current = {
        supported: caps.supported,
        reason: caps.reason,
        capabilities: caps,
      };
      setWebgpuCapabilities(caps);
      setWebgpuSupported(caps.supported);
      setWebgpuError(caps.reason || null);
      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(
          JSON.stringify({
            type: "relay.hello",
            webgpu_supported: caps.supported,
            webgpu_error: caps.reason || null,
            loaded_webgpu_model: webGpuDriver.getLoadedModel(),
          })
        );
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!hasWebGpuProvider) return;
    void refreshWebGpuCacheStatus();
  }, [hasWebGpuProvider, refreshWebGpuCacheStatus]);

  useEffect(() => {
    return webGpuDriver.subscribe({
      onProgress: (p) => {
        if (mountedRef.current) setWebgpuProgress(p);
      },
      onLoadedModelChange: (m) => {
        if (mountedRef.current) {
          setWebgpuLoadedModel(m);
          if (m) {
            void refreshWebGpuCacheStatus();
          }
          const ws = wsRef.current;
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(
              JSON.stringify({
                type: "relay.hello",
                webgpu_supported: webgpuCapRef.current.supported,
                webgpu_error: webgpuCapRef.current.reason || null,
                loaded_webgpu_model: m,
              })
            );
          }
        }
      },
      onContextClamped: (notice) => {
        if (mountedRef.current) setClampNotice(notice);
      },
      onFailureRecovery: (recovery) => {
        if (mountedRef.current) {
          setWebgpuFailureRecovery(recovery);
        }
      },
      onSpeedMetrics: (metrics) => {
        if (!mountedRef.current) return;
        const prev = speedSamplesRef.current.get(metrics.model) ?? [];
        const next = recordWebGpuSpeedSample(prev, {
          completionTokens: metrics.completionTokens,
          evalDurationMs: metrics.evalDurationMs,
        });
        speedSamplesRef.current.set(metrics.model, next);

        if (!canEditWebGpuModelRef.current) return;
        if (readStorageFlag(speedNudgeDismissKey(activeUserIdRef.current, metrics.model))) return;

        const nudge = evaluateWebGpuSpeedNudge({
          model: metrics.model,
          samples: next,
          capabilities: webgpuCapRef.current.capabilities,
        });
        if (nudge) {
          setWebgpuSpeedNudge(nudge);
        }
      },
    });
  }, [refreshWebGpuCacheStatus]);

  // Warn before closing tab if a browser-local generation is in progress.
  useEffect(() => {
    if (activeJobs <= 0) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [activeJobs]);

  const activeUserId = currentUser?.id ?? null;

  useEffect(() => {
    speedSamplesRef.current.clear();
    setWebgpuFailureRecovery(null);
    setWebgpuSpeedNudge(null);
    setWebgpuAutoDowngradedFrom(null);
  }, [activeUserId]);

  useEffect(() => {
    setWebgpuFailureRecovery(null);
    setWebgpuSpeedNudge(null);
    if (effectiveActorModel?.model && effectiveActorModel.model !== LOW_TIER_WEBGPU_MODEL) {
      setWebgpuAutoDowngradedFrom(null);
    }
  }, [effectiveActorModel?.providerId, effectiveActorModel?.model]);

  const dismissClampNotice = useCallback(() => setClampNotice(null), []);
  const dismissFailureRecovery = useCallback(() => setWebgpuFailureRecovery(null), []);
  const dismissAutoDowngradeNotice = useCallback(() => setWebgpuAutoDowngradedFrom(null), []);
  const dismissSpeedNudge = useCallback(() => {
    setWebgpuSpeedNudge((prev) => {
      if (prev) {
        writeStorageFlag(speedNudgeDismissKey(activeUserIdRef.current, prev.currentModel));
      }
      return null;
    });
  }, []);

  const preloadWebGpu = useCallback(async (model: string, contextSize?: number | null) => {
    await webGpuDriver.preload(model, contextSize);
  }, []);
  const unloadWebGpu = useCallback(async () => {
    await webGpuDriver.unload();
  }, []);

  const switchWebGpuModel = useCallback(
    async (nextModel: string, opts?: { targetContextSize?: number }) => {
      const currentRef = effectiveActorModelRef.current;
      const activeProvider = currentRef?.providerId
        ? allProvidersRef.current.find((p) => p.id === currentRef.providerId)
        : undefined;
      if (activeProvider && activeProvider.type !== "webgpu") {
        // User already switched away from WebGPU; clear stale toasts without overwriting their active provider.
        setWebgpuFailureRecovery(null);
        setWebgpuSpeedNudge(null);
        return;
      }
      if (onSwitchWebGpuModel) {
        await onSwitchWebGpuModel(nextModel, opts);
      }
      setWebgpuFailureRecovery(null);
      setWebgpuSpeedNudge(null);
      if (
        activeJobsRef.current === 0 &&
        webGpuDriver.getLoadedModel() &&
        webGpuDriver.getLoadedModel() !== nextModel
      ) {
        await webGpuDriver.unload();
      }
    },
    [onSwitchWebGpuModel]
  );

  // Guarded one-time Low-tier auto-down-tier from untouched, uncached 3B default to SmolLM2 1.7B.
  useEffect(() => {
    if (!currentUser || !canEditWebGpuModel || !onSwitchWebGpuModel) return;
    if (!webgpuCapabilities || webgpuCapabilities.tier !== "low") return;
    if (!cachedWebGpuModelsLoaded) return;
    if (!effectiveActorModel?.providerId || effectiveActorModel.model !== DEFAULT_WEBGPU_MODEL) {
      return;
    }
    const activeProvider = allProviders.find((p) => p.id === effectiveActorModel.providerId);
    if (!activeProvider || activeProvider.type !== "webgpu") return;
    if (cachedWebGpuModels.has(DEFAULT_WEBGPU_MODEL)) return;

    const flagKey = lowTierHandledKey(currentUser.id);
    if (autoDowngradeAttemptedRef.current.has(flagKey) || readStorageFlag(flagKey)) {
      return;
    }

    autoDowngradeAttemptedRef.current.add(flagKey);
    void switchWebGpuModel(LOW_TIER_WEBGPU_MODEL, { targetContextSize: 4096 })
      .then(() => {
        writeStorageFlag(flagKey);
        if (mountedRef.current) {
          setWebgpuAutoDowngradedFrom(DEFAULT_WEBGPU_MODEL);
        }
      })
      .catch(() => {
        autoDowngradeAttemptedRef.current.delete(flagKey);
      });
  }, [
    allProviders,
    cachedWebGpuModels,
    cachedWebGpuModelsLoaded,
    canEditWebGpuModel,
    currentUser,
    effectiveActorModel?.model,
    effectiveActorModel?.providerId,
    onSwitchWebGpuModel,
    switchWebGpuModel,
    webgpuCapabilities,
  ]);

  useEffect(() => {
    if (!shouldConnect) {
      if (wsRef.current) {
        wsRef.current.close(1000);
        wsRef.current = null;
      }
      setWsState("idle");
      return;
    }

    let disposed = false;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    const sendJson = (ws: WebSocket, payload: Record<string, unknown>) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(payload));
      }
    };

    const resolveAuthorizedRemoteBaseUrl = async (
      providerId: string | null | undefined,
      driver: RemoteProviderDriverType
    ): Promise<string | null> => {
      if (!providerId) {
        throw new RemoteDriverError("invalid_url", "Remote relay request is missing provider_id.");
      }
      const match = (list: LLMProvider[]) =>
        list.find(
          (p) =>
            p.id === providerId &&
            p.is_enabled &&
            p.type === driver &&
            p.credential_storage === "browser"
        );
      let provider = match(allProvidersRef.current);
      if (!provider) {
        try {
          const refreshed = await api.listProviders();
          if (mountedRef.current) {
            setAllProviders(refreshed);
            setBrowserProviders(
              refreshed.filter((p) => p.type === "browser_ollama" || p.type === "webgpu")
            );
          }
          allProvidersRef.current = refreshed;
          provider = match(refreshed);
        } catch {
          // fall through to rejection below
        }
      }
      if (!provider) {
        throw new RemoteDriverError(
          "blocked_by_policy",
          "Provider is not registered for browser-credentialed relay on this account."
        );
      }
      return provider.base_url;
    };

    const executeLlmDispatch = async (
      req: RelayLlmRequest,
      emitChunk: (delta: string) => void,
      signal: AbortSignal
    ) => {
      if (req.driver === "webgpu") {
        if (req.options.tools && req.options.tools.length > 0) {
          throw new RemoteDriverError(
            "tools_unsupported",
            "WebGPU models do not support native GM tool calling."
          );
        }
        return webGpuDriver.run(req, emitChunk, signal);
      }
      if (req.driver === "browser_ollama") {
        return runBrowserOllamaChat(req, emitChunk, signal);
      }
      if (
        req.driver !== "ollama" &&
        req.driver !== "openai_compat" &&
        req.driver !== "openrouter" &&
        req.driver !== "aihorde" &&
        req.driver !== "nanogpt"
      ) {
        throw new RemoteDriverError("inference_failed", "Unsupported relay driver.");
      }
      const remoteDriver = req.driver;
      const authorizedBaseUrl = await resolveAuthorizedRemoteBaseUrl(
        req.provider_id,
        remoteDriver
      );
      const token = getProviderCredential(activeUserId, req.provider_id);
      const cleanReq: RelayLlmRequest = {
        type: "llm.request",
        request_id: String(req.request_id || ""),
        driver: remoteDriver,
        provider_id: req.provider_id ?? null,
        mode: req.mode === "stream" ? "stream" : "complete",
        base_url: authorizedBaseUrl ?? undefined,
        model: String(req.model || ""),
        messages: Array.isArray(req.messages) ? req.messages : [],
        options: req.options,
      };
      return runRemoteProviderChat(cleanReq, token, emitChunk, signal);
    };

    const handleLlmRequest = async (ws: WebSocket, req: RelayLlmRequest) => {
      const controller = new AbortController();
      inflightRef.current.set(req.request_id, controller);
      setActiveJobs((n) => n + 1);
      try {
        const emitChunk = (delta: string) => {
          sendJson(ws, { type: "llm.chunk", request_id: req.request_id, delta });
        };
        const result = await executeLlmDispatch(req, emitChunk, controller.signal);

        sendJson(ws, {
          type: "llm.done",
          request_id: req.request_id,
          content: result.content,
          thinking: result.thinking || "",
          done_reason: result.done_reason || null,
          prompt_tokens: typeof result.prompt_tokens === "number" ? result.prompt_tokens : null,
          completion_tokens: typeof result.completion_tokens === "number" ? result.completion_tokens : null,
          cache_read_tokens:
            typeof result.cache_read_tokens === "number" &&
            Number.isFinite(result.cache_read_tokens) &&
            result.cache_read_tokens >= 0
              ? Math.floor(result.cache_read_tokens)
              : null,
          cache_creation_tokens:
            typeof result.cache_creation_tokens === "number" &&
            Number.isFinite(result.cache_creation_tokens) &&
            result.cache_creation_tokens >= 0
              ? Math.floor(result.cache_creation_tokens)
              : null,
          eval_duration_ms:
            typeof result.eval_duration_ms === "number" &&
            Number.isFinite(result.eval_duration_ms) &&
            result.eval_duration_ms >= 0
              ? Math.round(result.eval_duration_ms)
              : null,
          cost_usd: extractCostUsd(result.cost_usd),
          tool_calls: result.tool_calls,
        });
      } catch (err: any) {
        if (!controller.signal.aborted) {
          const msg = String(err?.message || "Local browser inference failed.");
          const lower = msg.toLowerCase();
          let code = "inference_failed";
          if (err instanceof RemoteDriverError) {
            code = err.code;
          } else if (err?.code === "tools_unsupported") {
            code = "tools_unsupported";
          } else if (req.driver === "webgpu") {
            code = mapWebGpuRelayErrorCode(err);
          } else if (lower.includes("not installed") || (lower.includes("model") && lower.includes("not found"))) {
            code = "model_not_found";
          } else if (err instanceof TypeError || lower.includes("failed to fetch") || lower.includes("networkerror")) {
            code = "cors_or_network_error";
          }
          sendJson(ws, {
            type: "llm.error",
            request_id: req.request_id,
            code,
            message: msg,
          });
        }
      } finally {
        inflightRef.current.delete(req.request_id);
        if (mountedRef.current) {
          setActiveJobs((n) => Math.max(0, n - 1));
        }
      }
    };

    const handleProbeRequest = async (ws: WebSocket, req: RelayProbeRequest) => {
      if (req.driver === "webgpu") {
        const check = await checkWebGpuAdapter();
        webgpuCapRef.current = {
          supported: check.supported,
          reason: check.reason,
          capabilities: check.capabilities,
        };
        if (mountedRef.current) {
          setWebgpuCapabilities(check.capabilities);
          setWebgpuSupported(check.supported);
          setWebgpuError(check.reason || null);
        }
        sendJson(ws, {
          type: "probe.result",
          request_id: req.request_id,
          reachable: check.supported,
          protocol: check.supported ? "openai_compat" : null,
          models: check.supported ? getWebGpuModelInfos() : [],
          error_code: check.supported ? null : "webgpu_unsupported",
          error: check.supported ? null : check.reason || "WebGPU is unavailable.",
        });
        return;
      }

      if (req.driver === "browser_ollama") {
        const res = await probeBrowserOllama(req.base_url);
        sendJson(ws, {
          type: "probe.result",
          request_id: req.request_id,
          reachable: res.reachable,
          protocol: res.protocol,
          models: res.models,
          error_code: res.error_code,
          error: res.error,
        });
        return;
      }

      const remoteDriver = req.driver as RemoteProviderDriverType;
      let authorizedBaseUrl: string | null = null;
      try {
        authorizedBaseUrl = await resolveAuthorizedRemoteBaseUrl(req.provider_id, remoteDriver);
      } catch (err) {
        const code = err instanceof RemoteDriverError ? err.code : "blocked_by_policy";
        const message =
          err instanceof Error
            ? err.message
            : "Provider is not authorized for browser-credentialed relay.";
        sendJson(ws, {
          type: "probe.result",
          request_id: req.request_id,
          reachable: false,
          protocol: null,
          models: [],
          error_code: code,
          error: message,
        });
        return;
      }

      const token = getProviderCredential(activeUserId, req.provider_id);
      const res = await probeRemoteProvider({
        type: remoteDriver,
        baseUrl: authorizedBaseUrl,
        token,
        requireToken: remoteDriver === "openrouter" || remoteDriver === "aihorde",
        providerId: req.provider_id,
      });
      sendJson(ws, {
        type: "probe.result",
        request_id: req.request_id,
        reachable: res.reachable,
        protocol: res.protocol,
        models: res.models,
        error_code: res.error_code,
        error: res.error,
      });
    };

    const connect = () => {
      if (disposed) return;
      setWsState(attempt === 0 ? "connecting" : "reconnecting");
      const ws = new WebSocket(buildWsUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (disposed) {
          ws.close(1000);
          return;
        }
        attempt = 0;
        setWsState("connected");
        const token = getStoredSessionToken();
        if (token) {
          sendJson(ws, { type: "relay.auth", token });
        }
        sendJson(ws, {
          type: "relay.hello",
          webgpu_supported: webgpuCapRef.current.supported,
          webgpu_error: webgpuCapRef.current.reason || null,
          loaded_webgpu_model: webGpuDriver.getLoadedModel(),
        });
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(String(event.data));
          if (!msg || typeof msg !== "object") return;
          if (msg.type === "relay.ping") {
            sendJson(ws, { type: "relay.pong", ts: msg.ts });
          } else if (msg.type === "llm.request") {
            void handleLlmRequest(ws, msg as RelayLlmRequest);
          } else if (msg.type === "llm.cancel") {
            const ctrl = inflightRef.current.get(String(msg.request_id || ""));
            ctrl?.abort();
          } else if (msg.type === "probe.request") {
            void handleProbeRequest(ws, msg as RelayProbeRequest);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        for (const ctrl of inflightRef.current.values()) {
          ctrl.abort();
        }
        inflightRef.current.clear();
        if (wsRef.current === ws) {
          wsRef.current = null;
        }
        if (disposed) return;
        attempt += 1;
        const delayMs = Math.min(15000, 1000 * Math.pow(2, Math.min(attempt, 4)));
        setWsState("reconnecting");
        reconnectTimer = window.setTimeout(connect, delayMs);
      };
    };

    connect();

    return () => {
      disposed = true;
      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer);
      }
      for (const ctrl of inflightRef.current.values()) {
        ctrl.abort();
      }
      inflightRef.current.clear();
      if (wsRef.current) {
        wsRef.current.close(1000);
        wsRef.current = null;
      }
    };
  }, [shouldConnect, activeUserId]);

  const value = useMemo<LocalRelayContextValue>(
    () => ({
      currentUserId: activeUserId,
      wsState,
      hasBrowserProviders,
      allProviders,
      browserProviders,
      activeJobs,
      webgpuSupported,
      webgpuError,
      webgpuCapabilities,
      cachedWebGpuModels,
      cachedWebGpuModelsLoaded,
      refreshWebGpuCacheStatus,
      webgpuLoadedModel,
      webgpuProgress,
      clampNotice,
      dismissClampNotice,
      webgpuFailureRecovery,
      dismissFailureRecovery,
      webgpuSpeedNudge,
      dismissSpeedNudge,
      webgpuAutoDowngradedFrom,
      dismissAutoDowngradeNotice,
      canEditWebGpuModel,
      switchWebGpuModel,
      preloadWebGpu,
      unloadWebGpu,
      refreshProviders,
      ensureConnected,
    }),
    [
      activeUserId,
      wsState,
      hasBrowserProviders,
      allProviders,
      browserProviders,
      activeJobs,
      webgpuSupported,
      webgpuError,
      webgpuCapabilities,
      cachedWebGpuModels,
      cachedWebGpuModelsLoaded,
      refreshWebGpuCacheStatus,
      webgpuLoadedModel,
      webgpuProgress,
      clampNotice,
      dismissClampNotice,
      webgpuFailureRecovery,
      dismissFailureRecovery,
      webgpuSpeedNudge,
      dismissSpeedNudge,
      webgpuAutoDowngradedFrom,
      dismissAutoDowngradeNotice,
      canEditWebGpuModel,
      switchWebGpuModel,
      preloadWebGpu,
      unloadWebGpu,
      refreshProviders,
      ensureConnected,
    ]
  );

  return (
    <LocalRelayContext.Provider value={value}>
      {children}
      <LocalRelayToastStack
        webgpuProgress={webgpuProgress}
        clampNotice={clampNotice}
        onDismissClamp={dismissClampNotice}
        webgpuFailureRecovery={webgpuFailureRecovery}
        onDismissRecovery={dismissFailureRecovery}
        webgpuSpeedNudge={webgpuSpeedNudge}
        onDismissSpeedNudge={dismissSpeedNudge}
        canEditWebGpuModel={canEditWebGpuModel}
        onSwitchWebGpuModel={onSwitchWebGpuModel ? switchWebGpuModel : undefined}
      />
    </LocalRelayContext.Provider>
  );
};
