import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api } from "../../api";
import {
  deleteProviderCredential,
  getProviderCredential,
} from "../../local/credentialVault";
import { probeBrowserOllama } from "../../local/ollamaDriver";
import {
  probeRemoteProvider,
  RemoteProviderDriverType,
} from "../../local/remoteProviderDriver";
import { checkWebGpuAdapter } from "../../local/webgpuCapabilities";
import { getWebGpuModelInfos } from "../../local/webgpuCatalog";
import { useOptionalLocalRelay } from "../../providers/LocalRelayContext";
import {
  ClientProbeReport,
  LLMProvider,
  ProviderCreatePayload,
  ProviderProbeResponse,
  ProviderUpdatePayload,
} from "../../types";

/** Client-side safety net; the server enforces its own 3 s probe timeout. */
const PROBE_CLIENT_TIMEOUT_MS = 8000;
const PROBE_CONCURRENCY = 4;

export interface ProviderStatus {
  state: "unknown" | "probing" | "connected" | "unreachable";
  result?: ProviderProbeResponse;
  /** Provider version this status belongs to; results for older versions are discarded. */
  forVersion: number;
}

export interface ProvidersStore {
  providers: LLMProvider[];
  status: Record<string, ProviderStatus>;
  loading: boolean;
  loadError: string | null;
  byId: (id: string | null | undefined) => LLMProvider | undefined;
  refresh: () => Promise<void>;
  probe: (id: string, opts?: { force?: boolean }) => Promise<void>;
  probeAll: (opts?: { force?: boolean }) => Promise<void>;
  create: (payload: ProviderCreatePayload, opts?: { skipAutoProbe?: boolean }) => Promise<LLMProvider>;
  update: (id: string, payload: ProviderUpdatePayload) => Promise<LLMProvider>;
  remove: (id: string) => Promise<void>;
}

export const ProvidersContext = createContext<ProvidersStore | null>(null);

/**
 * Single source of truth for providers and their live status. Every tab that shows providers
 * (management cards, model pickers) reads this store, so edits/deletes are reflected everywhere.
 */
export const ProvidersProvider: React.FC<{
  children: React.ReactNode;
  /**
   * Whether this store may probe system providers. The admin area does; the user profile does
   * not (users only see the last server-side status and cannot trigger connections).
   */
  probeSystem?: boolean;
}> = ({ children, probeSystem = true }) => {
  const relay = useOptionalLocalRelay();
  const [providers, setProviders] = useState<LLMProvider[]>([]);
  const [status, setStatus] = useState<Record<string, ProviderStatus>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const providersRef = useRef<LLMProvider[]>([]);
  const inflight = useRef<Map<string, AbortController>>(new Map());
  const mounted = useRef(true);

  const commitProviders = useCallback((next: LLMProvider[]) => {
    providersRef.current = next;
    setProviders(next);
  }, []);

  const abortProbe = useCallback((id: string) => {
    inflight.current.get(id)?.abort();
    inflight.current.delete(id);
  }, []);

  const probe = useCallback(
    async (id: string, opts?: { force?: boolean }) => {
      const target = providersRef.current.find((p) => p.id === id);
      if (!target) return;
      const isBrowserLocal = target.type === "browser_ollama" || target.type === "webgpu";
      if (!probeSystem && target.scope === "system" && !isBrowserLocal) return;
      abortProbe(id);
      const controller = new AbortController();
      inflight.current.set(id, controller);
      const timer = setTimeout(() => controller.abort(), PROBE_CLIENT_TIMEOUT_MS);
      const version = target.version;
      setStatus((s) => ({ ...s, [id]: { state: "probing", forVersion: version, result: s[id]?.result } }));
      try {
        let result: ProviderProbeResponse;
        const canPersistClientProbe = target.scope === "user" || probeSystem;
        if (target.type === "browser_ollama") {
          const localRes = await probeBrowserOllama(target.base_url ?? undefined, controller.signal);
          const report: ClientProbeReport = {
            reachable: localRes.reachable,
            protocol: localRes.protocol,
            models: localRes.models,
            error_code: localRes.error_code,
            error: localRes.error,
          };
          result = canPersistClientProbe
            ? await api.reportClientProbe(id, report, controller.signal)
            : {
                provider_id: id,
                reachable: localRes.reachable,
                protocol: localRes.protocol,
                models: localRes.models,
                chat_models: localRes.models.filter((m) => !m.is_embedding).map((m) => m.name),
                embedding_models: localRes.models.filter((m) => m.is_embedding).map((m) => m.name),
                error_code: localRes.error_code,
                error: localRes.error,
                config_version: version,
                probed_at: new Date().toISOString(),
                from_cache: false,
              };
        } else if (target.type === "webgpu") {
          const check = await checkWebGpuAdapter();
          const models = check.supported ? getWebGpuModelInfos() : [];
          const report: ClientProbeReport = {
            reachable: check.supported,
            protocol: check.supported ? "openai_compat" : null,
            models,
            error_code: check.supported ? null : "webgpu_unsupported",
            error: check.supported ? null : check.reason || "WebGPU is unavailable.",
          };
          result = canPersistClientProbe
            ? await api.reportClientProbe(id, report, controller.signal)
            : {
                provider_id: id,
                reachable: check.supported,
                protocol: check.supported ? "openai_compat" : null,
                models,
                chat_models: models.map((m) => m.name),
                embedding_models: [],
                error_code: check.supported ? null : "webgpu_unsupported",
                error: check.supported ? null : check.reason || "WebGPU is unavailable.",
                config_version: version,
                probed_at: new Date().toISOString(),
                from_cache: false,
              };
        } else if (target.credential_storage === "browser") {
          const token = getProviderCredential(relay?.currentUserId, id);
          const localRes = await probeRemoteProvider({
            type: target.type as RemoteProviderDriverType,
            baseUrl: target.base_url,
            token,
            requireToken:
              target.type === "openrouter" || target.type === "aihorde",
            providerId: id,
            configVersion: version,
            signal: controller.signal,
          });
          const report: ClientProbeReport = {
            reachable: localRes.reachable,
            protocol: localRes.protocol,
            models: localRes.models,
            error_code: localRes.error_code,
            error: localRes.error,
          };
          result = await api.reportClientProbe(id, report, controller.signal);
        } else {
          result = await api.probeProvider(id, { force: opts?.force, signal: controller.signal });
        }
        const current = providersRef.current.find((p) => p.id === id);
        // Drop stale answers: the provider was edited/removed while the request was in flight.
        if (!mounted.current || controller.signal.aborted || !current || current.version !== version) return;
        setStatus((s) => ({
          ...s,
          [id]: { state: result.reachable ? "connected" : "unreachable", result, forVersion: version },
        }));
      } catch {
        if (!mounted.current || controller.signal.aborted) {
          // Aborted by us: either superseded (a newer probe owns the status) or timed out.
          if (inflight.current.get(id) === controller && mounted.current) {
            setStatus((s) => ({ ...s, [id]: { state: "unreachable", forVersion: version } }));
          }
          return;
        }
        setStatus((s) => ({ ...s, [id]: { state: "unreachable", forVersion: version } }));
      } finally {
        clearTimeout(timer);
        if (inflight.current.get(id) === controller) inflight.current.delete(id);
      }
    },
    [abortProbe, probeSystem, relay?.currentUserId]
  );

  const probeAll = useCallback(
    async (opts?: { force?: boolean }) => {
      const queue = providersRef.current
        .filter(
          (p) =>
            p.is_enabled &&
            p.usable &&
            (probeSystem ||
              p.scope !== "system" ||
              p.type === "browser_ollama" ||
              p.type === "webgpu")
        )
        .map((p) => p.id);
      const workers = Array.from({ length: Math.min(PROBE_CONCURRENCY, queue.length) }, async () => {
        for (let id = queue.shift(); id !== undefined; id = queue.shift()) {
          await probe(id, opts);
        }
      });
      await Promise.all(workers);
    },
    [probe, probeSystem]
  );

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.listProviders();
      if (!mounted.current) return;
      commitProviders(list);
      setLoadError(null);
      setStatus((s) => {
        const next: Record<string, ProviderStatus> = {};
        for (const p of list) if (s[p.id]) next[p.id] = s[p.id];
        return next;
      });
    } catch (err: any) {
      if (mounted.current) setLoadError(err?.message || "Failed to load providers.");
    } finally {
      if (mounted.current) setLoading(false);
    }
  }, [commitProviders]);

  const initialBootRef = useRef({ refresh, probeAll });
  initialBootRef.current = { refresh, probeAll };

  useEffect(() => {
    mounted.current = true;
    const controllers = inflight.current;
    (async () => {
      await initialBootRef.current.refresh();
      if (mounted.current) await initialBootRef.current.probeAll();
    })();
    return () => {
      mounted.current = false;
      controllers.forEach((c) => c.abort());
      controllers.clear();
    };
  }, []);

  const create = useCallback(
    async (payload: ProviderCreatePayload, opts?: { skipAutoProbe?: boolean }) => {
      const created = await api.createProvider(payload);
      commitProviders([...providersRef.current, created]);
      if (!opts?.skipAutoProbe) {
        void probe(created.id, { force: true });
      }
      void relay?.refreshProviders();
      return created;
    },
    [commitProviders, probe, relay]
  );

  const update = useCallback(
    async (id: string, payload: ProviderUpdatePayload) => {
      abortProbe(id);
      const updated = await api.updateProvider(id, payload);
      commitProviders(providersRef.current.map((p) => (p.id === id ? updated : p)));
      setStatus((s) => ({ ...s, [id]: { state: "unknown", forVersion: updated.version } }));
      void probe(id, { force: true });
      void relay?.refreshProviders();
      return updated;
    },
    [abortProbe, commitProviders, probe, relay]
  );

  const remove = useCallback(
    async (id: string) => {
      await api.deleteProvider(id);
      deleteProviderCredential(relay?.currentUserId, id);
      abortProbe(id);
      commitProviders(providersRef.current.filter((p) => p.id !== id));
      setStatus((s) => {
        const { [id]: _removed, ...rest } = s;
        return rest;
      });
      void relay?.refreshProviders();
    },
    [abortProbe, commitProviders, relay]
  );

  const byId = useCallback(
    (id: string | null | undefined) => (id ? providers.find((p) => p.id === id) : undefined),
    [providers]
  );

  const value = useMemo<ProvidersStore>(
    () => ({ providers, status, loading, loadError, byId, refresh, probe, probeAll, create, update, remove }),
    [providers, status, loading, loadError, byId, refresh, probe, probeAll, create, update, remove]
  );

  return <ProvidersContext.Provider value={value}>{children}</ProvidersContext.Provider>;
};

export function useProviders(): ProvidersStore {
  const ctx = useContext(ProvidersContext);
  if (!ctx) throw new Error("useProviders must be used inside <ProvidersProvider>.");
  return ctx;
}
