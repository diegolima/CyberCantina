import React, { useEffect, useState } from "react";
import { AlertTriangle, Check, Loader2, Plug, Trash2 } from "lucide-react";
import { ApiError, api } from "../../api";
import {
  deleteProviderCredential,
  getProviderCredential,
  setProviderCredential,
} from "../../local/credentialVault";
import { isSecureContextForRelay, probeBrowserOllama } from "../../local/ollamaDriver";
import {
  probeRemoteProvider,
  RemoteProviderDriverType,
} from "../../local/remoteProviderDriver";
import { WebGpuCapabilities } from "../../local/types";
import {
  checkWebGpuAdapter,
  formatBytesShort,
  formatWebGpuTierLabel,
  probeWebGpuCapabilities,
} from "../../local/webgpuCapabilities";
import { getWebGpuModelInfos } from "../../local/webgpuCatalog";
import { useOptionalLocalRelay } from "../../providers/LocalRelayContext";
import {
  LLMProvider,
  PromptCacheTtl,
  ProviderColor,
  ProviderCredentialStoreMode,
  ProviderProbeResponse,
  ProviderReference,
  ProviderScope,
  ProviderType,
} from "../../types";
import { PROVIDER_COLORS, ProviderColorPill, describeProbeError } from "./ProviderBadges";
import { useProviders } from "./ProvidersContext";
import { InfoTooltip } from "../shared/InfoTooltip";
import { OllamaEnvGuide } from "./OllamaEnvGuide";
import {
  DEFAULT_NAME_BY_TYPE,
  PRESET_NAMES,
  PRESET_URLS,
  describeProviderReference,
  getDefaultUrlForType,
  getProviderTypeGroups,
  pickSuggestedProviderColor,
} from "./providerFormHelpers";

type EditorProps =
  | {
      mode: "edit";
      provider: LLMProvider;
      credentialStoreMode?: ProviderCredentialStoreMode;
      deleteOnly?: boolean;
      onDone: () => void;
    }
  | {
      mode: "create";
      scope: ProviderScope;
      credentialStoreMode?: ProviderCredentialStoreMode;
      onDone: () => void;
    };

const PRESET_CLOUD_HOSTS = new Set([
  "openrouter.ai",
  "oai.stablehorde.net",
  "nano-gpt.com",
  "api.nano-gpt.com",
]);

function isPresetCloudOrSentinelUrl(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed || trimmed === "webgpu://browser") return true;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" && PRESET_CLOUD_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

function hostOf(raw: string): string | null {
  try {
    return new URL(raw.trim()).host.toLowerCase();
  } catch {
    return null;
  }
}

/** Create / edit form for one provider. Saves and deletes commit immediately. */
export const ProviderEditor: React.FC<EditorProps> = (props) => {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const existing = props.mode === "edit" ? props.provider : null;
  const deleteOnly = props.mode === "edit" && props.deleteOnly;
  const scope: ProviderScope = existing ? existing.scope : (props as { scope: ProviderScope }).scope;
  const credentialStoreMode: ProviderCredentialStoreMode =
    props.credentialStoreMode ?? "prefer_server";
  const initialStoreInBrowser =
    scope === "user" &&
    (credentialStoreMode === "browser_only"
      ? true
      : credentialStoreMode === "server_only"
        ? false
        : existing
          ? existing.credential_storage === "browser"
          : credentialStoreMode === "prefer_browser");

  const initialType: ProviderType = existing?.type ?? "ollama";
  const [providerType, setProviderType] = useState<ProviderType>(initialType);
  const [name, setName] = useState(existing?.name ?? "");
  const [url, setUrl] = useState(
    existing?.base_url ?? getDefaultUrlForType(initialType, scope)
  );
  const [token, setToken] = useState("");
  const [clearToken, setClearToken] = useState(false);
  const [storeInBrowser, setStoreInBrowser] = useState(initialStoreInBrowser);
  const [promptCacheTtl, setPromptCacheTtl] = useState<PromptCacheTtl>(
    existing?.prompt_cache_ttl ?? "off"
  );
  const [color, setColor] = useState<ProviderColor>(
    existing?.color ?? pickSuggestedProviderColor(store.providers)
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ProviderProbeResponse | null>(null);
  const [needsCorsSetup, setNeedsCorsSetup] = useState(false);
  const [corsConfirmed, setCorsConfirmed] = useState(false);
  const [webgpuCheck, setWebgpuCheck] = useState<WebGpuCapabilities | null>(
    () => relay?.webgpuCapabilities ?? null
  );
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [blockers, setBlockers] = useState<ProviderReference[]>([]);

  const isWebGpu = providerType === "webgpu";
  const isBrowserOllama = providerType === "browser_ollama";
  const isBrowserLocal = isWebGpu || isBrowserOllama;
  const supportsPromptCache =
    providerType === "openrouter" || providerType === "openai_compat";
  const typeGroups = getProviderTypeGroups(scope);
  const showBrowserCredentialOption = !isBrowserLocal && scope === "user";
  const browserCheckDisabled =
    deleteOnly ||
    credentialStoreMode === "server_only" ||
    credentialStoreMode === "browser_only";
  const effectiveStoreInBrowser = showBrowserCredentialOption
    ? credentialStoreMode === "browser_only"
      ? true
      : credentialStoreMode === "server_only"
        ? false
        : storeInBrowser
    : false;
  const isPausedBrowserUnderServerOnly =
    props.mode === "edit" &&
    showBrowserCredentialOption &&
    existing?.credential_storage === "browser" &&
    credentialStoreMode === "server_only";
  const vaultToken = existing
    ? getProviderCredential(relay?.currentUserId, existing.id)
    : null;
  const hasExistingBrowserToken = Boolean(
    existing?.credential_storage === "browser" && vaultToken
  );
  const hasExistingServerToken = Boolean(
    existing?.credential_storage !== "browser" && existing?.has_bearer_token
  );
  const effectiveHasSavedToken = effectiveStoreInBrowser
    ? hasExistingBrowserToken
    : hasExistingServerToken;
  const isRemoteHttpMixedContent = (() => {
    if (
      !effectiveStoreInBrowser ||
      (providerType !== "ollama" && providerType !== "openai_compat") ||
      typeof window === "undefined" ||
      window.location.protocol !== "https:"
    ) {
      return false;
    }
    try {
      const parsed = new URL(url.trim());
      const host = parsed.hostname.toLowerCase();
      return (
        parsed.protocol === "http:" &&
        host !== "localhost" &&
        host !== "127.0.0.1" &&
        host !== "[::1]"
      );
    } catch {
      return false;
    }
  })();

  useEffect(() => {
    if (!isWebGpu) return;
    let cancelled = false;
    void probeWebGpuCapabilities().then((res) => {
      if (!cancelled) setWebgpuCheck(res);
    });
    return () => {
      cancelled = true;
    };
  }, [isWebGpu]);

  const urlMissing =
    (providerType === "ollama" || providerType === "openai_compat") &&
    url.trim() === "";
  const canReuseExistingOrVaultOpenRouterKey =
    props.mode === "edit" &&
    (effectiveStoreInBrowser
      ? hasExistingBrowserToken
      : existing?.credential_storage === "browser"
        ? isPausedBrowserUnderServerOnly || Boolean(vaultToken)
        : hasExistingServerToken);
  const tokenMissing =
    (providerType === "openrouter" ||
      providerType === "nanogpt" ||
      (providerType === "aihorde" && effectiveStoreInBrowser)) &&
    !token.trim() &&
    !canReuseExistingOrVaultOpenRouterKey;
  const hostChanged =
    !!existing &&
    !isBrowserLocal &&
    existing.base_url !== null &&
    hostOf(url) !== null &&
    hostOf(url) !== hostOf(existing.base_url);
  const tokenRequired =
    hostChanged && effectiveHasSavedToken && !token && !clearToken;
  const canSave = !urlMissing && !tokenMissing && !saving && !tokenRequired && (props.mode === "create" || name.trim() !== "");

  const defaultUrlFor = (ptype: ProviderType): string => getDefaultUrlForType(ptype, scope);

  const selectProviderType = (nextType: ProviderType) => {
    setProviderType(nextType);
    setTestResult(null);
    setNeedsCorsSetup(false);
    setCorsConfirmed(false);
    setPromptCacheTtl("off");
    if (!name || PRESET_NAMES.has(name)) {
      setName(DEFAULT_NAME_BY_TYPE[nextType]);
    }
    if (nextType === "webgpu") {
      setUrl(getDefaultUrlForType("webgpu", scope));
    } else if (!url || PRESET_URLS.has(url) || isPresetCloudOrSentinelUrl(url)) {
      setUrl(getDefaultUrlForType(nextType, scope));
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    setNeedsCorsSetup(false);
    setCorsConfirmed(false);
    setPromptCacheTtl("off");
    setError(null);
    try {
      const effectiveUrl = url.trim() || defaultUrlFor(providerType);
      if (isBrowserOllama) {
        relay?.ensureConnected();
        const localRes = await probeBrowserOllama(effectiveUrl);
        setNeedsCorsSetup(Boolean(localRes.needsCorsOrLnaSetup));
        setCorsConfirmed(Boolean(localRes.corsConfirmed));
        if (existing) {
          const synced = await api.reportClientProbe(existing.id, {
            reachable: localRes.reachable,
            protocol: localRes.protocol,
            models: localRes.models,
            error_code: localRes.error_code,
            error: localRes.error,
          });
          setTestResult(synced);
        } else {
          setTestResult({
            provider_id: null,
            reachable: localRes.reachable,
            protocol: localRes.protocol,
            models: localRes.models,
            chat_models: localRes.models.filter((m) => !m.is_embedding).map((m) => m.name),
            embedding_models: localRes.models.filter((m) => m.is_embedding).map((m) => m.name),
            error_code: localRes.error_code,
            error: localRes.error,
            config_version: 0,
            probed_at: new Date().toISOString(),
            from_cache: false,
          });
        }
        return;
      }
      if (isWebGpu) {
        relay?.ensureConnected();
        const check = await checkWebGpuAdapter();
        setWebgpuCheck(check.capabilities);
        const models = check.supported ? getWebGpuModelInfos() : [];
        if (existing) {
          const synced = await api.reportClientProbe(existing.id, {
            reachable: check.supported,
            protocol: check.supported ? "openai_compat" : null,
            models,
            error_code: check.supported ? null : "webgpu_unsupported",
            error: check.supported ? null : check.reason || "WebGPU is unavailable.",
          });
          setTestResult(synced);
        } else {
          setTestResult({
            provider_id: null,
            reachable: check.supported,
            protocol: check.supported ? "openai_compat" : null,
            models,
            chat_models: models.map((m) => m.name),
            embedding_models: [],
            error_code: check.supported ? null : "webgpu_unsupported",
            error: check.supported ? null : check.reason || "WebGPU is unavailable.",
            config_version: 0,
            probed_at: new Date().toISOString(),
            from_cache: false,
          });
        }
        return;
      }
      if (effectiveStoreInBrowser) {
        relay?.ensureConnected();
        const candidateToken =
          token.trim() ||
          (existing?.credential_storage === "browser" ? vaultToken : null);
        const localRes = await probeRemoteProvider({
          type: providerType as RemoteProviderDriverType,
          baseUrl: effectiveUrl,
          token: candidateToken,
          requireToken:
            providerType === "openrouter" || providerType === "aihorde",
          providerId: existing?.id ?? null,
          configVersion: existing?.version ?? 0,
        });
        if (existing && existing.credential_storage === "browser") {
          const synced = await api.reportClientProbe(existing.id, {
            reachable: localRes.reachable,
            protocol: localRes.protocol,
            models: localRes.models,
            error_code: localRes.error_code,
            error: localRes.error,
          });
          setTestResult(synced);
        } else {
          setTestResult(localRes);
        }
        return;
      }
      const result = await api.probeProviderDraft({
        provider_id: existing?.id ?? null,
        type: providerType,
        base_url: effectiveUrl,
        bearer_token: token || null,
      });
      setTestResult(result);
    } catch (err: any) {
      setError(err?.message || "Connection test failed.");
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      const effectiveUrl = url.trim() || defaultUrlFor(providerType);
      const userId = relay?.currentUserId;
      if (props.mode === "create") {
        const created = await store.create(
          {
            name: name.trim() || null,
            type: providerType,
            scope,
            color,
            is_enabled: true,
            credential_storage: effectiveStoreInBrowser ? "browser" : "server",
            settings: {
              base_url: effectiveUrl,
              bearer_token:
                isBrowserLocal || effectiveStoreInBrowser ? null : token || null,
              prompt_cache_ttl: supportsPromptCache ? promptCacheTtl : "off",
            },
          },
          { skipAutoProbe: effectiveStoreInBrowser }
        );
        if (effectiveStoreInBrowser) {
          relay?.ensureConnected();
          if (token.trim()) {
            setProviderCredential(userId, created.id, token.trim());
          }
          void store.probe(created.id, { force: true });
          void relay?.refreshProviders();
        }
      } else {
        const p = props.provider;
        const nextPromptCacheTtl =
          supportsPromptCache && promptCacheTtl !== (p.prompt_cache_ttl ?? "off")
            ? promptCacheTtl
            : undefined;
        if (showBrowserCredentialOption && effectiveStoreInBrowser) {
          relay?.ensureConnected();
          const updated = await store.update(p.id, {
            expected_version: p.version,
            name: name.trim() !== p.name ? name.trim() : undefined,
            color: color !== p.color ? color : undefined,
            base_url:
              !isWebGpu && url.trim() !== (p.base_url ?? "")
                ? effectiveUrl || undefined
                : undefined,
            clear_bearer_token: p.has_bearer_token ? true : undefined,
            credential_storage: "browser",
            prompt_cache_ttl: nextPromptCacheTtl,
          });
          if (clearToken) {
            deleteProviderCredential(userId, updated.id);
          } else if (token.trim()) {
            setProviderCredential(userId, updated.id, token.trim());
          } else if (p.credential_storage !== "browser") {
            deleteProviderCredential(userId, updated.id);
          }
          void relay?.refreshProviders();
        } else if (isPausedBrowserUnderServerOnly && !token.trim()) {
          // Preserve paused browser state when only editing metadata under server_only.
          await store.update(p.id, {
            expected_version: p.version,
            name: name.trim() !== p.name ? name.trim() : undefined,
            color: color !== p.color ? color : undefined,
            base_url:
              !isWebGpu && url.trim() !== (p.base_url ?? "")
                ? effectiveUrl || undefined
                : undefined,
            prompt_cache_ttl: nextPromptCacheTtl,
          });
        } else {
          const migrationToken =
            !token.trim() &&
            p.credential_storage === "browser" &&
            !isPausedBrowserUnderServerOnly
              ? vaultToken || ""
              : token.trim();
          const updated = await store.update(p.id, {
            expected_version: p.version,
            name: name.trim() !== p.name ? name.trim() : undefined,
            color: color !== p.color ? color : undefined,
            base_url:
              !isWebGpu && url.trim() !== (p.base_url ?? "")
                ? effectiveUrl || undefined
                : undefined,
            bearer_token: isBrowserLocal
              ? undefined
              : migrationToken || undefined,
            clear_bearer_token: isBrowserLocal
              ? undefined
              : clearToken || undefined,
            credential_storage: isBrowserLocal ? undefined : "server",
            prompt_cache_ttl: nextPromptCacheTtl,
          });
          if (showBrowserCredentialOption) {
            deleteProviderCredential(userId, updated.id);
            void relay?.refreshProviders();
          }
        }
      }
      props.onDone();
    } catch (err) {
      const apiErr = err as ApiError;
      if (apiErr.status === 409 && apiErr.references?.length) {
        setBlockers(apiErr.references);
      } else if (apiErr.status === 409 && /changed elsewhere/i.test(apiErr.message)) {
        setConflict(true);
      }
      setError(apiErr.message || "Saving the provider failed.");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (props.mode !== "edit") return;
    setSaving(true);
    setError(null);
    try {
      await store.remove(props.provider.id);
      props.onDone();
    } catch (err) {
      const apiErr = err as ApiError;
      if (apiErr.references?.length) setBlockers(apiErr.references);
      setError(apiErr.message || "Deleting the provider failed.");
      setConfirmDelete(false);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="provider-editor">
      {deleteOnly && (
        <div className="provider-note">
          Personal providers are currently disabled by the administrator. You can still delete this one.
        </div>
      )}

      <div className="form-group">
        <label className="form-label">Provider Type</label>
        <div className="provider-type-groups">
          {typeGroups.map((group) => (
            <div key={group.id} className="provider-type-group">
              <div className="provider-type-group-label">{group.label}</div>
              <div className="provider-type-grid">
                {group.items.map((item) => (
                  <button
                    key={item.type}
                    type="button"
                    disabled={deleteOnly || props.mode === "edit"}
                    className={`btn ${providerType === item.type ? "btn--primary" : "btn--subtle"}`}
                    style={{ padding: "7px 10px", fontSize: "0.8rem" }}
                    onClick={() => selectProviderType(item.type)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className={isWebGpu ? "" : "grid-2"}>
        <div className="form-group">
          <label className="form-label">Name</label>
          <input
            className="form-input"
            value={name}
            disabled={deleteOnly}
            placeholder={
              props.mode === "create"
                ? providerType === "openai_compat"
                  ? "Defaults to “OpenAI-Compatible”"
                  : providerType === "openrouter"
                  ? "Defaults to “OpenRouter”"
                  : providerType === "nanogpt"
                  ? "Defaults to “NanoGPT”"
                  : providerType === "aihorde"
                  ? "Defaults to “AI Horde”"
                  : providerType === "browser_ollama"
                  ? "Defaults to “Ollama (Browser Relay)”"
                  : providerType === "webgpu"
                  ? "Defaults to “WebGPU”"
                  : "Defaults to “Ollama”"
                : undefined
            }
            maxLength={60}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        {!isWebGpu && (
          <div className="form-group">
            <label className="form-label provider-label-row">
              <span>
                {isBrowserOllama
                  ? "Local Ollama URL"
                  : providerType === "openai_compat"
                    ? "API Base URL"
                    : "Server URL"}
              </span>
              {isBrowserOllama ? (
                <span className="form-hint">(loopback only: localhost or 127.0.0.1)</span>
              ) : (
                <InfoTooltip
                  align="right"
                  text={
                    providerType === "openai_compat"
                      ? "Compatible with OpenAI, Groq, Together, vLLM, LM Studio, llama.cpp, and similar endpoints."
                      : providerType === "openrouter"
                        ? "Default endpoint: https://openrouter.ai/api/v1"
                        : providerType === "nanogpt"
                          ? "Default endpoint: https://nano-gpt.com/api/v1"
                          : providerType === "aihorde"
                            ? "Default endpoint: https://oai.stablehorde.net/v1"
                            : scope === "system"
                              ? "Default local server URL: http://localhost:11434 (use http://host.docker.internal:11434 if running CyberCantina inside Docker)."
                              : "Remote Ollama endpoint URL (must be publicly reachable; private or loopback addresses are blocked for personal providers)."
                  }
                />
              )}
            </label>
            <input
              className="form-input"
              value={url}
              disabled={deleteOnly || providerType === "aihorde"}
              placeholder={
                providerType === "openai_compat"
                  ? "https://api.openai.com/v1"
                  : providerType === "openrouter"
                  ? "https://openrouter.ai/api/v1"
                  : providerType === "nanogpt"
                  ? "https://nano-gpt.com/api/v1"
                  : providerType === "aihorde"
                  ? "https://oai.stablehorde.net/v1"
                  : "http://localhost:11434"
              }
              onChange={(e) => setUrl(e.target.value)}
              aria-invalid={urlMissing}
            />
          </div>
        )}
      </div>

      {isWebGpu && (
        <div className="provider-note" style={{ marginBottom: 12 }}>
          <div>
            <strong>Zero-install WebGPU inference:</strong> runs quantized 1.7B–8B models directly inside
            your browser via WebLLM. First load downloads 1.8–5.7 GB into browser cache, and context
            windows are automatically clamped to 4k–8k tokens per model to fit GPU memory.
          </div>
          {webgpuCheck && (
            <>
              <div style={{ marginTop: 6, color: webgpuCheck.supported ? "var(--accent-emerald)" : "var(--accent-amber)" }}>
                {webgpuCheck.supported
                  ? `✓ WebGPU adapter ready (${formatWebGpuTierLabel(webgpuCheck.tier)}).`
                  : `⚠ ${webgpuCheck.reason}`}
              </div>
              <div className="webgpu-diag-grid">
                <div className="webgpu-diag-item">
                  <span className="webgpu-diag-label">Adapter</span>
                  <span className="webgpu-diag-value">
                    {!webgpuCheck.adapterFound
                      ? "N/A"
                      : [webgpuCheck.adapterInfo.vendor, webgpuCheck.adapterInfo.architecture]
                          .filter(Boolean)
                          .join(" / ") || "Hidden by browser"}
                  </span>
                </div>
                <div className="webgpu-diag-item">
                  <span className="webgpu-diag-label">shader-f16</span>
                  <span className="webgpu-diag-value">
                    {!webgpuCheck.adapterFound
                      ? "N/A"
                      : webgpuCheck.hasShaderF16
                        ? "Supported"
                        : "Missing"}
                  </span>
                </div>
                <div className="webgpu-diag-item">
                  <span className="webgpu-diag-label">Buffer / Binding</span>
                  <span className="webgpu-diag-value">
                    {!webgpuCheck.adapterFound
                      ? "N/A"
                      : `${formatBytesShort(webgpuCheck.maxBufferSize)} / ${formatBytesShort(
                          webgpuCheck.maxStorageBufferBindingSize
                        )}`}
                  </span>
                </div>
                <div className="webgpu-diag-item">
                  <span className="webgpu-diag-label">Free Cache Quota</span>
                  <span className="webgpu-diag-value">
                    {webgpuCheck.storageAvailableBytes !== null
                      ? formatBytesShort(webgpuCheck.storageAvailableBytes)
                      : "Unknown"}
                  </span>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {isBrowserOllama && (
        <div className="provider-note" style={{ marginBottom: 12 }}>
          <div>
            <strong>Local GPU via Browser Relay:</strong> your browser connects directly to Ollama on
            this computer and relays tokens while this tab stays open. Requires{" "}
            <code>OLLAMA_ORIGINS="{typeof window !== "undefined" ? window.location.origin : "*"}"</code>{" "}
            and clicking <strong>Allow</strong> on the browser&apos;s Local Network Access prompt.
          </div>
          {!isSecureContextForRelay() && (
            <div className="provider-warning" role="status" style={{ marginTop: 8 }}>
              <AlertTriangle size={13} />
              <span>
                Browser Relay requires a secure context (<code>https://</code> or{" "}
                <code>localhost</code>). Because this page is loaded over plain{" "}
                <code>http://</code> from a remote address, your browser will likely block local
                Ollama requests.
              </span>
            </div>
          )}
        </div>
      )}

      {!isBrowserLocal && (
        <div className="form-group">
          {isPausedBrowserUnderServerOnly && (
            <div className="provider-warning" role="status" style={{ marginBottom: 8 }}>
              <AlertTriangle size={13} /> Browser-stored credentials are currently disabled by the
              administrator. Enter a key below to store it on the server, or wait until browser
              storage is re-enabled.
            </div>
          )}
          <label className="form-label">
            {providerType === "openrouter"
              ? "OpenRouter API Key"
              : providerType === "nanogpt"
              ? "NanoGPT API Key"
              : providerType === "aihorde"
              ? "AI Horde API Key"
              : providerType === "openai_compat"
              ? "API Key / Bearer token"
              : "Bearer token"}{" "}
            <span className="form-hint">
              {providerType === "openrouter"
                ? "(required, sk-or-v1-...)"
                : providerType === "nanogpt"
                ? "(required)"
                : providerType === "aihorde"
                ? effectiveStoreInBrowser
                  ? "(required when stored in browser)"
                  : "(optional, defaults to anonymous 0000000000)"
                : providerType === "openai_compat"
                ? "(optional; required by most cloud APIs)"
                : "(optional, for hosted/cloud endpoints)"}
            </span>
          </label>
          <input
            type="password"
            autoComplete="new-password"
            className="form-input"
            value={token}
            disabled={deleteOnly || clearToken}
            placeholder={
              effectiveHasSavedToken
                ? effectiveStoreInBrowser
                  ? "•••••••• saved in this browser. Type to replace"
                  : "•••••••• saved. Type to replace"
                : props.mode === "edit" &&
                    existing?.credential_storage === "browser" &&
                    effectiveStoreInBrowser
                  ? "No key saved in this browser — enter key"
                  : props.mode === "edit" &&
                      existing?.credential_storage !== "browser" &&
                      effectiveStoreInBrowser &&
                      existing?.has_bearer_token
                    ? "Re-enter key to store in this browser"
                    : providerType === "openrouter"
                      ? "sk-or-v1-..."
                      : providerType === "nanogpt"
                        ? "Enter your NanoGPT API key"
                        : providerType === "aihorde"
                          ? effectiveStoreInBrowser
                            ? "Enter your AI Horde API key"
                            : "Leave blank to use anonymous key (0000000000)"
                          : "Leave empty if not needed"
            }
            onChange={(e) => setToken(e.target.value)}
          />
          {showBrowserCredentialOption && (
            <div className="provider-inline-check-row">
              <label
                className="provider-inline-check"
                style={{
                  marginTop: 0,
                  opacity: browserCheckDisabled ? 0.72 : 1,
                }}
              >
                <input
                  type="checkbox"
                  checked={effectiveStoreInBrowser}
                  disabled={browserCheckDisabled}
                  onChange={(e) => {
                    setStoreInBrowser(e.target.checked);
                    setTestResult(null);
                  }}
                />
                <span>
                  Store in Browser only
                  {(credentialStoreMode === "server_only" ||
                    credentialStoreMode === "browser_only") && (
                    <>
                      {" "}
                      <span className="form-hint">
                        {credentialStoreMode === "server_only"
                          ? "(disabled by administrator: server storage only)"
                          : "(enforced by administrator)"}
                      </span>
                    </>
                  )}
                </span>
              </label>
              <InfoTooltip
                align="left"
                text="When checked, your API key stays in this browser and requests run directly from your browser instead of the server."
              />
            </div>
          )}
          {props.mode === "edit" &&
            existing?.credential_storage !== "browser" &&
            effectiveStoreInBrowser &&
            existing?.has_bearer_token && (
              <div className="form-hint" style={{ marginTop: 4 }}>
                The existing server-stored key cannot be retrieved; enter it above to move it to
                this browser (saving clears the server copy).
              </div>
            )}
          {isRemoteHttpMixedContent && (
            <div className="provider-warning" role="status" style={{ marginTop: 6 }}>
              <AlertTriangle size={13} /> This page is loaded over HTTPS; browsers block direct{" "}
              <code>http://</code> requests to non-loopback servers. Use an{" "}
              <code>https://</code> endpoint with CORS enabled.
            </div>
          )}
          {effectiveHasSavedToken && (
            <label className="provider-inline-check" style={{ marginTop: 4 }}>
              <input
                type="checkbox"
                checked={clearToken}
                disabled={deleteOnly}
                onChange={(e) => {
                  setClearToken(e.target.checked);
                  if (e.target.checked) setToken("");
                }}
              />
              {effectiveStoreInBrowser ? "Remove the browser-saved token" : "Remove the saved token"}
            </label>
          )}
          {tokenRequired && (
            <div className="provider-warning" role="alert">
              <AlertTriangle size={13} /> The server host changed. For safety, enter the token again or remove it, so
              the saved token is never sent to a different server.
            </div>
          )}
        </div>
      )}

      {supportsPromptCache && (
        <div className="form-group">
          <div className="provider-label-row">
            <label className="form-label" htmlFor="provider-prompt-cache-ttl" style={{ marginBottom: 0 }}>
              Prompt Cache (Claude)
            </label>
            <InfoTooltip
              align="left"
              text="Opt-in Anthropic cache_control breakpoints for Phase 4 Storyteller prose on Claude models. Off (default) avoids cache-write surcharges if you pause >5m between turns. 5m writes cost 1.25× (refresh free on hit); 1h writes cost 2.0× and survive longer reading pauses. Both discount cached reads ~90% (0.1×). Custom proxy model aliases must contain 'claude'."
            />
          </div>
          <select
            id="provider-prompt-cache-ttl"
            className="field-select"
            value={promptCacheTtl}
            disabled={deleteOnly}
            onChange={(e) => setPromptCacheTtl(e.target.value as PromptCacheTtl)}
          >
            <option value="off">Off — No cache write surcharge (Default)</option>
            <option value="5m">5m TTL — 1.25× write, ~90% off steady-pace reads</option>
            <option value="1h">1h TTL — 2.0× write, ~90% off across long pauses</option>
          </select>
          <div className="form-hint" style={{ marginTop: 4 }}>
            Applies to Phase 4 Storyteller prose on Claude models.
            {providerType === "openai_compat"
              ? " Only enable if this gateway supports Anthropic cache_control blocks (e.g., LiteLLM)."
              : ""}
          </div>
        </div>
      )}

      <div className="form-group">
        <label className="form-label">Colour</label>
        <div className="provider-color-picker" role="radiogroup" aria-label="Provider colour">
          {PROVIDER_COLORS.map((c) => (
            <button
              key={c.value}
              type="button"
              role="radio"
              aria-checked={color === c.value}
              disabled={deleteOnly}
              className={`provider-color-option ${color === c.value ? "selected" : ""}`}
              onClick={() => setColor(c.value)}
            >
              <ProviderColorPill color={c.value}>{c.label}</ProviderColorPill>
            </button>
          ))}
        </div>
      </div>

      {testResult && (
        <div
          className={`provider-test-result ${testResult.reachable ? "ok" : "fail"}`}
          role="status"
        >
          {testResult.reachable ? (
            <>
              <Check size={13} /> Connected ({testResult.protocol === "openai_compat" ? "OpenAI-compatible" : "Ollama"}):{" "}
              {testResult.chat_models.length} chat model(s), {testResult.embedding_models.length} embedding
              model(s).
              {providerType === "nanogpt" && (
                <span> (Reachability &amp; catalog verified; API key is checked on first turn.)</span>
              )}
            </>
          ) : (
            <>
              <AlertTriangle size={13} /> {describeProbeError(testResult.error_code)}
              {testResult.error ? ` (${testResult.error})` : ""}
            </>
          )}
        </div>
      )}

      {needsCorsSetup && isBrowserOllama && (
        <div style={{ marginTop: 8 }}>
          <OllamaEnvGuide
            title={
              corsConfirmed
                ? "Ollama is running, but blocked browser access (CORS)"
                : "Ollama CORS / Browser Access Setup"
            }
            description="Allow this origin and restart Ollama (also click Allow on the browser's Local Network Access prompt and disable localhost blocking in ad-blockers):"
            envVars={[
              {
                name: "OLLAMA_ORIGINS",
                value: typeof window !== "undefined" ? window.location.origin : "*",
              },
            ]}
            defaultCollapsed={!corsConfirmed}
            collapseToggleLabel="Already running? Show Ollama CORS setup"
          />
        </div>
      )}

      {error && (
        <div className="auth-alert auth-alert-error" role="alert">
          <AlertTriangle size={14} />
          <span>{error}</span>
        </div>
      )}
      {blockers.length > 0 && (
        <ul className="provider-blockers">
          {blockers.map((b, i) => (
            <li key={i}>Used by {describeProviderReference(b)}</li>
          ))}
        </ul>
      )}
      {conflict && (
        <button type="button" className="btn btn-sm" onClick={() => void store.refresh().then(props.onDone)}>
          Reload provider
        </button>
      )}

      <div className="provider-editor-actions">
        <div>
          {props.mode === "edit" &&
            (confirmDelete ? (
              <span className="provider-confirm">
                Delete “{props.provider.name}”?{" "}
                <button type="button" className="btn btn-danger btn-sm" disabled={saving} onClick={handleDelete}>
                  Yes, delete
                </button>{" "}
                <button type="button" className="btn btn-sm" onClick={() => setConfirmDelete(false)}>
                  Keep
                </button>
              </span>
            ) : (
              <button type="button" className="btn btn-danger btn-sm" onClick={() => setConfirmDelete(true)}>
                <Trash2 size={13} /> Delete
              </button>
            ))}
        </div>
        <div className="provider-editor-actions-right">
          {!deleteOnly && (
            <button
              type="button"
              className="btn btn-sm"
              disabled={testing || urlMissing}
              onClick={handleTest}
              title="Check the connection with the values above, before saving"
            >
              {testing ? <Loader2 size={13} className="spin" /> : <Plug size={13} />} Test connection
            </button>
          )}
          <button type="button" className="btn btn-sm" onClick={props.onDone}>
            {props.mode === "create" ? "Cancel" : "Close"}
          </button>
          {!deleteOnly && (
            <button type="button" className="btn btn-amber btn-sm" disabled={!canSave} onClick={handleSave}>
              <Check size={13} /> {saving ? "Saving…" : props.mode === "create" ? "Add provider" : "Save"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
