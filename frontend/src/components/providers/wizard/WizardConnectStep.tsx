import React from "react";
import { AlertTriangle, Check, ExternalLink, Loader2, Plug } from "lucide-react";
import { isSecureContextForRelay } from "../../../local/ollamaDriver";
import type {
  LLMProvider,
  ProbeErrorCode,
  ProviderCredentialStoreMode,
  ProviderModelInfo,
  ProviderType,
} from "../../../types";
import { OllamaEnvGuide } from "../OllamaEnvGuide";
import { describeProbeError } from "../ProviderBadges";
import {
  CLOUD_PROVIDER_PRESETS,
  LOCAL_DAEMON_PRESETS,
  getCloudProviderPreset,
  getLocalDaemonPreset,
} from "./wizardPresets";
import type {
  CloudPresetId,
  LocalDaemonId,
  LocalPlacement,
  WizardScope,
} from "./wizardTypes";

export interface ProbeBannerState {
  reachable: boolean;
  protocol: "ollama_native" | "openai_compat" | null;
  chatModels: string[];
  modelsInfo: ProviderModelInfo[];
  errorCode: ProbeErrorCode | null;
  error: string | null;
  needsCorsOrLnaSetup?: boolean;
  corsConfirmed?: boolean;
  dockerAutoSwitchedUrl?: string | null;
}

export interface WizardLocalConnectProps {
  mode: "local";
  scope: WizardScope;
  daemonId: LocalDaemonId;
  placement: LocalPlacement;
  url: string;
  matchingExisting: LLMProvider | null;
  reuseExisting: boolean;
  testing: boolean;
  probeResult: ProbeBannerState | null;
  onSelectDaemon: (id: LocalDaemonId) => void;
  onChangePlacement: (p: LocalPlacement) => void;
  onChangeUrl: (url: string) => void;
  onChangeReuseExisting: (reuse: boolean) => void;
  onTestConnection: () => void;
}

export interface WizardCloudConnectProps {
  mode: "cloud";
  scope: WizardScope;
  credentialStoreMode: ProviderCredentialStoreMode;
  presetId: CloudPresetId;
  url: string;
  token: string;
  storeInBrowser: boolean;
  hasSavedBrowserVaultKey?: boolean;
  matchingExisting: LLMProvider | null;
  reuseExisting: boolean;
  testing: boolean;
  probeResult: ProbeBannerState | null;
  onSelectPreset: (id: CloudPresetId) => void;
  onChangeUrl: (url: string) => void;
  onChangeToken: (token: string) => void;
  onChangeStoreInBrowser: (val: boolean) => void;
  onChangeReuseExisting: (reuse: boolean) => void;
  onTestConnection: () => void;
}

export type WizardConnectStepProps = WizardLocalConnectProps | WizardCloudConnectProps;

function computeEffectiveStoreInBrowser(
  scope: WizardScope,
  credentialStoreMode: ProviderCredentialStoreMode,
  storeInBrowser: boolean
): boolean {
  if (scope !== "user") return false;
  if (credentialStoreMode === "browser_only") return true;
  if (credentialStoreMode === "server_only") return false;
  return storeInBrowser;
}

export const WizardConnectStep: React.FC<WizardConnectStepProps> = (props) => {
  if (props.mode === "local") {
    const daemon = getLocalDaemonPreset(props.daemonId);
    const isAdmin = props.scope === "system";
    const isBrowserRelay = !isAdmin || props.placement === "browser";
    const effectiveType: ProviderType =
      props.daemonId === "ollama" && isBrowserRelay ? "browser_ollama" : daemon.providerType;
    const relayUnsupportedForDaemon = isBrowserRelay && !daemon.supportsBrowserRelay;
    const localInputBlocked = isAdmin && relayUnsupportedForDaemon;
    const secureContextOk = effectiveType !== "browser_ollama" || isSecureContextForRelay();
    const browserOrigin = typeof window !== "undefined" ? window.location.origin : "*";
    const localPlaceholder =
      props.scope === "user" && !daemon.supportsBrowserRelay
        ? "https://your-endpoint.example/v1"
        : daemon.defaultUrl;

    return (
      <div className="wizard-step-body">
        <div className="wizard-step-intro">
          <h3 className="wizard-step-title">Connect Local AI Server</h3>
          <p className="wizard-step-subtitle">
            Pick the app you run locally and verify CyberCantina can reach it.
          </p>
        </div>

        <div className="wizard-section-block">
          <div className="wizard-field-label">Which local AI app are you using?</div>
          <div className="wizard-pill-grid">
            {LOCAL_DAEMON_PRESETS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`btn btn-sm${props.daemonId === item.id ? " btn-amber" : ""}`}
                onClick={() => props.onSelectDaemon(item.id)}
              >
                {item.label}
                {item.supportsBrowserRelay ? " · Relay" : ""}
              </button>
            ))}
          </div>
          <div className="form-hint">{daemon.description}</div>
        </div>

        {isAdmin ? (
          <div className="wizard-section-block">
            <div className="wizard-field-label">Where is {daemon.label} running?</div>
            <div className="wizard-dual-grid">
              <button
                type="button"
                className={`wizard-mini-card${props.placement === "server" ? " is-selected" : ""}`}
                onClick={() => props.onChangePlacement("server")}
              >
                <div className="wizard-mini-card-title">Same machine or local network</div>
                <div className="wizard-mini-card-desc">
                  Connects from the CyberCantina server (auto-checks <code>localhost</code> and{" "}
                  <code>host.docker.internal</code>).
                </div>
              </button>
              <button
                type="button"
                className={`wizard-mini-card${props.placement === "browser" ? " is-selected" : ""}`}
                onClick={() => props.onChangePlacement("browser")}
              >
                <div className="wizard-mini-card-title">This browsing device (remote server)</div>
                <div className="wizard-mini-card-desc">
                  Connects directly from your browser via Browser Relay while this tab stays open.
                </div>
              </button>
            </div>
          </div>
        ) : (
          <div className="provider-note">
            Personal providers connect to your computer through your browser (<strong>Browser Relay</strong>), because personal server-side loopback URLs are blocked.
          </div>
        )}

        {relayUnsupportedForDaemon && (
          <div className="provider-warning" role="status">
            <AlertTriangle size={14} />
            <span>
              <strong>Browser Relay currently supports Ollama only.</strong> Support for{" "}
              {daemon.label} and other OpenAI-compatible local servers is planned for a future
              update.{" "}
              {isAdmin
                ? "Choose 'Same machine or local network' above if CyberCantina runs on the same network, or select Ollama."
                : "Pick Ollama for local Browser Relay, or enter a publicly reachable https:// URL below."}
            </span>
          </div>
        )}

        {effectiveType === "browser_ollama" && !secureContextOk && (
          <div className="auth-alert auth-alert-error" role="alert">
            <AlertTriangle size={15} />
            <span>
              <strong>Secure context required for Browser Relay:</strong> your browser requires{" "}
              <code>https://</code> or <code>localhost</code> to reach local Ollama. Because this
              page is loaded over plain <code>http://</code> from a remote address, browser requests
              to Ollama will likely be blocked. Serve CyberCantina over HTTPS
              {isAdmin ? " or switch to 'Same machine or local network'" : ""}.
            </span>
          </div>
        )}

        {props.matchingExisting && (
          <div className="wizard-reuse-banner">
            <div>
              <div className="wizard-reuse-title">
                Existing provider found: <strong>{props.matchingExisting.name}</strong>
              </div>
              <div className="form-hint">
                Reuse your configured provider without duplicating entries, or create a separate one.
              </div>
            </div>
            <div className="wizard-reuse-actions">
              <button
                type="button"
                className={`btn btn-sm${props.reuseExisting ? " btn-amber" : ""}`}
                onClick={() => props.onChangeReuseExisting(true)}
              >
                Reuse existing
              </button>
              <button
                type="button"
                className={`btn btn-sm${!props.reuseExisting ? " btn-amber" : ""}`}
                onClick={() => props.onChangeReuseExisting(false)}
              >
                Create new
              </button>
            </div>
          </div>
        )}

        <div className="wizard-url-test-row">
          <div className="form-group" style={{ flex: 1, marginBottom: 0 }}>
            <label className="form-label" htmlFor="wizard-local-url">
              {daemon.label} URL
            </label>
            <input
              id="wizard-local-url"
              className="form-input"
              value={props.url}
              disabled={localInputBlocked}
              placeholder={localPlaceholder}
              onChange={(e) => props.onChangeUrl(e.target.value)}
            />
          </div>
          <button
            type="button"
            className="btn btn-amber"
            disabled={localInputBlocked || props.testing || !props.url.trim()}
            onClick={props.onTestConnection}
          >
            {props.testing ? <Loader2 size={14} className="spin" /> : <Plug size={14} />}
            <span>{props.testing ? "Testing…" : "Test Connection"}</span>
          </button>
        </div>

        {props.probeResult && (
          <div className="wizard-probe-feedback">
            {props.probeResult.reachable ? (
              <div className="provider-test-result ok" role="status">
                <Check size={14} />
                <span>
                  Connected ({props.probeResult.protocol === "openai_compat" ? "OpenAI-compatible" : "Ollama"}):{" "}
                  {props.probeResult.chatModels.length} chat model(s) found.
                  {props.probeResult.dockerAutoSwitchedUrl && (
                    <>
                      {" "}
                      Automatically switched from <code>localhost</code> to{" "}
                      <code>{props.probeResult.dockerAutoSwitchedUrl}</code> for Docker access.
                    </>
                  )}
                </span>
              </div>
            ) : (
              <>
                <div className="provider-test-result fail" role="alert">
                  <AlertTriangle size={14} />
                  <span>
                    {props.probeResult.error ||
                      describeProbeError(props.probeResult.errorCode)}
                  </span>
                </div>

                {effectiveType === "browser_ollama" && props.probeResult.needsCorsOrLnaSetup && (
                  <OllamaEnvGuide
                    title={
                      props.probeResult.corsConfirmed
                        ? "Ollama is running, but blocked browser access (CORS)"
                        : "Ollama CORS / Browser Access Setup"
                    }
                    description="Allow this origin, restart Ollama, and click Allow on the browser's Local Network Access prompt:"
                    envVars={[{ name: "OLLAMA_ORIGINS", value: browserOrigin }]}
                    defaultCollapsed={!props.probeResult.corsConfirmed}
                    collapseToggleLabel="Already running? Show Ollama CORS setup"
                  />
                )}
              </>
            )}
          </div>
        )}
      </div>
    );
  }

  // Cloud mode
  const preset = getCloudProviderPreset(props.presetId);
  const nativePresets = CLOUD_PROVIDER_PRESETS.filter((p) => p.tier === "native");
  const directPresets = CLOUD_PROVIDER_PRESETS.filter((p) => p.tier === "direct");
  const showBrowserOption = props.scope === "user";
  const effectiveStoreInBrowser = computeEffectiveStoreInBrowser(
    props.scope,
    props.credentialStoreMode,
    props.storeInBrowser
  );
  const storageLocked =
    props.credentialStoreMode === "server_only" || props.credentialStoreMode === "browser_only";
  const keyRequired =
    preset.providerType === "openrouter" ||
    preset.providerType === "nanogpt" ||
    (preset.providerType === "aihorde" && effectiveStoreInBrowser);
  const canReuseSavedKey = Boolean(
    props.matchingExisting &&
      props.reuseExisting &&
      (effectiveStoreInBrowser
        ? Boolean(props.hasSavedBrowserVaultKey)
        : props.matchingExisting.has_bearer_token)
  );
  const missingRequiredKey = keyRequired && !props.token.trim() && !canReuseSavedKey;

  const isMixedContentHttp = (() => {
    if (
      !effectiveStoreInBrowser ||
      preset.providerType !== "openai_compat" ||
      typeof window === "undefined" ||
      window.location.protocol !== "https:"
    ) {
      return false;
    }
    try {
      const parsed = new URL(props.url.trim());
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

  return (
    <div className="wizard-step-body">
      <div className="wizard-step-intro">
        <h3 className="wizard-step-title">Connect Cloud AI Service</h3>
        <p className="wizard-step-subtitle">
          Pick a native CyberCantina integration or a direct OpenAI-compatible cloud API.
        </p>
      </div>

      <div className="wizard-section-block">
        <div className="wizard-field-label">Recommended Native Integrations</div>
        <div className="wizard-cloud-native-grid">
          {nativePresets.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`wizard-mini-card${props.presetId === item.id ? " is-selected" : ""}`}
              onClick={() => props.onSelectPreset(item.id)}
            >
              <div className="wizard-mini-card-title">{item.label}</div>
              <div className="wizard-mini-card-desc">{item.description}</div>
            </button>
          ))}
        </div>
      </div>

      <div className="wizard-section-block">
        <div className="wizard-field-label">Direct Cloud APIs (OpenAI-Compatible)</div>
        <div className="wizard-pill-grid">
          {directPresets.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`btn btn-sm${props.presetId === item.id ? " btn-amber" : ""}`}
              onClick={() => props.onSelectPreset(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {props.matchingExisting && (
        <div className="wizard-reuse-banner">
          <div>
            <div className="wizard-reuse-title">
              Existing provider found: <strong>{props.matchingExisting.name}</strong>
            </div>
            <div className="form-hint">
              Reuse your saved connection or create a new provider entry.
            </div>
          </div>
          <div className="wizard-reuse-actions">
            <button
              type="button"
              className={`btn btn-sm${props.reuseExisting ? " btn-amber" : ""}`}
              onClick={() => props.onChangeReuseExisting(true)}
            >
              Reuse existing
            </button>
            <button
              type="button"
              className={`btn btn-sm${!props.reuseExisting ? " btn-amber" : ""}`}
              onClick={() => props.onChangeReuseExisting(false)}
            >
              Create new
            </button>
          </div>
        </div>
      )}

      <div className="wizard-cloud-fields">
        <div className="grid-2">
          <div className="form-group">
            <label className="form-label" htmlFor="wizard-cloud-url">
              Endpoint URL
            </label>
            <input
              id="wizard-cloud-url"
              className="form-input"
              value={props.url}
              disabled={preset.providerType === "aihorde"}
              placeholder="https://api.example.com/v1"
              onChange={(e) => props.onChangeUrl(e.target.value)}
            />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="wizard-cloud-key">
              API Key{" "}
              <span className="form-hint">
                {keyRequired
                  ? "(required)"
                  : preset.providerType === "aihorde"
                    ? "(optional; anonymous 0000000000)"
                    : "(optional)"}
              </span>
            </label>
            <input
              id="wizard-cloud-key"
              type="password"
              autoComplete="new-password"
              className="form-input"
              value={props.token}
              placeholder={canReuseSavedKey ? "•••••••• saved (leave blank to keep)" : "Paste API key…"}
              onChange={(e) => props.onChangeToken(e.target.value)}
            />
            <div className="form-hint">
              {preset.keyHint}{" "}
              {preset.keyHelpUrl && (
                <a
                  href={preset.keyHelpUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="wizard-inline-link"
                >
                  Open keys page <ExternalLink size={11} />
                </a>
              )}
            </div>
          </div>
        </div>

        {showBrowserOption && (
          <div className="wizard-byop-storage-row">
            <label className="provider-inline-check" style={{ marginTop: 0 }}>
              <input
                type="checkbox"
                checked={effectiveStoreInBrowser}
                disabled={storageLocked}
                onChange={(e) => props.onChangeStoreInBrowser(e.target.checked)}
              />
              <span>
                <strong>Keep my API key in this browser only</strong> (requests run directly from
                your browser instead of the server)
                {props.credentialStoreMode === "server_only" && (
                  <span className="form-hint"> — disabled by administrator</span>
                )}
                {props.credentialStoreMode === "browser_only" && (
                  <span className="form-hint"> — enforced by administrator</span>
                )}
              </span>
            </label>
          </div>
        )}

        {isMixedContentHttp && (
          <div className="provider-warning" role="status">
            <AlertTriangle size={14} />
            <span>
              This page is loaded over HTTPS; browsers block direct <code>http://</code> requests in
              browser-only mode. Use an <code>https://</code> endpoint with CORS enabled.
            </span>
          </div>
        )}
      </div>

      <div className="wizard-url-test-row">
        <button
          type="button"
          className="btn btn-amber"
          disabled={props.testing || !props.url.trim() || missingRequiredKey}
          onClick={props.onTestConnection}
        >
          {props.testing ? <Loader2 size={14} className="spin" /> : <Plug size={14} />}
          <span>{props.testing ? "Testing…" : "Test Connection & Fetch Models"}</span>
        </button>
      </div>

      {props.probeResult && (
        <div className="wizard-probe-feedback">
          {props.probeResult.reachable ? (
            <div className="provider-test-result ok" role="status">
              <Check size={14} />
              <span>
                Connected to {preset.label}: {props.probeResult.chatModels.length} chat model(s)
                loaded.
                {preset.providerType === "nanogpt" && (
                  <span> (Reachability &amp; catalog verified; API key is checked on first turn.)</span>
                )}
              </span>
            </div>
          ) : (
            <div className="provider-test-result fail" role="alert">
              <AlertTriangle size={14} />
              <span>
                {props.probeResult.error || describeProbeError(props.probeResult.errorCode)}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
