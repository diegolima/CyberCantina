import React, { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronRight, RefreshCw, X } from "lucide-react";
import { ApiError } from "../../api";
import { hasProviderCredential } from "../../local/credentialVault";
import { useOptionalLocalRelay } from "../../providers/LocalRelayContext";
import { LLMProvider, ProviderCredentialStoreMode, ProviderReference } from "../../types";
import { ProviderColorPill, ScopeBadge, StatusDot } from "./ProviderBadges";
import { ProviderEditor } from "./ProviderEditor";
import { ProviderStatus, useProviders } from "./ProvidersContext";
import { describeProviderReference } from "./providerFormHelpers";

export interface ProviderCardProps {
  provider: LLMProvider;
  status?: ProviderStatus;
  expanded: boolean;
  /** True when the viewer may edit/delete this provider. */
  canEdit: boolean;
  credentialStoreMode?: ProviderCredentialStoreMode;
  onToggle: () => void;
  onProbe: () => void;
}

/** Collapsible row: compact summary header, quick enable/disable switch, and full editor when expanded. */
export const ProviderCard: React.FC<ProviderCardProps> = ({
  provider,
  status,
  expanded,
  canEdit,
  credentialStoreMode = "prefer_server",
  onToggle,
  onProbe,
}) => {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const [togglingEnabled, setTogglingEnabled] = useState(false);
  const [toggleError, setToggleError] = useState<string | null>(null);
  const [toggleBlockers, setToggleBlockers] = useState<ProviderReference[]>([]);

  const models = status?.result?.models ?? provider.cached_models;
  const chat = models.filter((m) => !m.is_embedding).length;
  const embed = models.length - chat;
  const probing = status?.state === "probing";
  const unusable = !provider.usable;
  const deleteOnly = provider.scope === "user" && provider.unusable_reason === "byop_disabled";
  const showEnableSwitch = canEdit && !deleteOnly;
  const isBrowserCred =
    provider.scope === "user" &&
    provider.credential_storage === "browser" &&
    provider.type !== "browser_ollama" &&
    provider.type !== "webgpu";
  const hasLocalCred = isBrowserCred
    ? hasProviderCredential(relay?.currentUserId, provider.id)
    : false;
  const requiresKey =
    provider.type === "openrouter" ||
    provider.type === "aihorde" ||
    provider.type === "nanogpt";

  const handleToggleEnabled = async () => {
    if (togglingEnabled || !showEnableSwitch) return;
    setTogglingEnabled(true);
    setToggleError(null);
    setToggleBlockers([]);
    try {
      await store.update(provider.id, {
        expected_version: provider.version,
        is_enabled: !provider.is_enabled,
      });
    } catch (err) {
      const apiErr = err as ApiError;
      if (apiErr.status === 409 && apiErr.references?.length) {
        setToggleBlockers(apiErr.references);
      }
      setToggleError(apiErr.message || "Updating the provider failed.");
    } finally {
      setTogglingEnabled(false);
    }
  };

  return (
    <div className={`provider-card ${expanded ? "expanded" : ""} ${unusable ? "unusable" : ""}`}>
      <div className="provider-card-header">
        <StatusDot provider={provider} status={status} />
        <ProviderColorPill color={provider.color}>{provider.name}</ProviderColorPill>
        <ScopeBadge scope={provider.scope} />
        {!provider.is_enabled && <span className="provider-flag">Disabled</span>}
        {provider.unusable_reason === "byop_disabled" && (
          <span className="provider-flag" title="Personal providers are disabled by the administrator">
            Unavailable
          </span>
        )}
        {provider.unusable_reason === "browser_storage_disabled" && (
          <span
            className="provider-flag"
            title="Browser-stored credentials are currently disabled by the administrator"
          >
            Browser Storage Disabled
          </span>
        )}
        {isBrowserCred && provider.unusable_reason !== "browser_storage_disabled" && (
          hasLocalCred ? (
            <span
              className="scope-badge scope-badge--user"
              title="API key or token is stored only in this browser"
            >
              Stored in this browser
            </span>
          ) : requiresKey ? (
            <span
              className="provider-flag"
              title="No credential is saved in this browser. Expand and enter your API key to use on this device."
            >
              Key missing in this browser
            </span>
          ) : (
            <span
              className="scope-badge scope-badge--user"
              title="Executes directly from this browser"
            >
              Browser execution
            </span>
          )
        )}
        <span className="provider-subtitle">
          {provider.base_url ?? "Managed by the administrator"}
          {models.length > 0 && ` · ${chat} chat, ${embed} embed`}
        </span>
        <span className="provider-card-actions">
          {showEnableSwitch && (
            <button
              type="button"
              role="switch"
              aria-checked={provider.is_enabled}
              aria-label={`${provider.is_enabled ? "Disable" : "Enable"} ${provider.name}`}
              title={provider.is_enabled ? "Enabled — click to disable" : "Disabled — click to enable"}
              disabled={togglingEnabled}
              className={`provider-switch ${provider.is_enabled ? "is-on" : ""}`}
              onClick={() => void handleToggleEnabled()}
            >
              <span className="provider-switch-thumb" aria-hidden="true" />
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm"
            onClick={onProbe}
            disabled={probing || unusable}
            aria-label={`Check connection of ${provider.name}`}
            title="Check connection"
          >
            <RefreshCw size={13} className={probing ? "spin" : undefined} />
          </button>
          {(canEdit || unusable) && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onToggle}
              aria-expanded={expanded}
              aria-label={`${expanded ? "Collapse" : "Edit"} ${provider.name}`}
            >
              {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            </button>
          )}
        </span>
      </div>
      {toggleError && (
        <div className="provider-card-inline-error" role="alert">
          <div className="provider-card-inline-error-body">
            <span className="provider-card-inline-error-msg">
              <AlertTriangle size={13} />
              <span>{toggleError}</span>
            </span>
            {toggleBlockers.length > 0 && (
              <ul className="provider-blockers">
                {toggleBlockers.map((b, i) => (
                  <li key={i}>Used by {describeProviderReference(b)}</li>
                ))}
              </ul>
            )}
            {/changed elsewhere/i.test(toggleError) && (
              <div>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setToggleError(null);
                    setToggleBlockers([]);
                    void store.refresh();
                  }}
                >
                  Reload provider
                </button>
              </div>
            )}
          </div>
          <button
            type="button"
            className="provider-card-inline-error-close"
            aria-label="Dismiss error"
            onClick={() => {
              setToggleError(null);
              setToggleBlockers([]);
            }}
          >
            <X size={13} />
          </button>
        </div>
      )}
      {expanded && canEdit && (
        <ProviderEditor
          key={provider.version}
          mode="edit"
          provider={provider}
          credentialStoreMode={credentialStoreMode}
          deleteOnly={deleteOnly}
          onDone={onToggle}
        />
      )}
    </div>
  );
};
