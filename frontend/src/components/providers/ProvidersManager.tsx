import React, { useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { LLMProvider, ProviderCredentialStoreMode } from "../../types";
import { InfoTooltip } from "../shared/InfoTooltip";
import { ProviderChip } from "./ProviderBadges";
import { ProviderCard } from "./ProviderCard";
import { ProviderEditor } from "./ProviderEditor";
import { useProviders } from "./ProvidersContext";

export interface ProvidersManagerProps {
  /**
   * "admin": the Admin area, where system providers are managed.
   * "profile": the user's Profile area. System providers are listed read-only with their last
   * known status (no details, no actions, no connection checks), for admins as well; they manage
   * system providers only in the Admin area.
   */
  variant: "admin" | "profile";
  /** BYOP policy from the server (admin toggle). */
  allowUserProviders: boolean;
  /** Admin policy governing personal provider credential storage. */
  credentialStoreMode?: ProviderCredentialStoreMode;
}

/** Provider fleet management. */
export const ProvidersManager: React.FC<ProvidersManagerProps> = ({
  variant,
  allowUserProviders,
  credentialStoreMode = "prefer_server",
}) => {
  const store = useProviders();
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const isAdminArea = variant === "admin";
  const system = store.providers.filter((p) => p.scope === "system");
  const personal = store.providers.filter((p) => p.scope === "user");
  const canAddPersonal = !isAdminArea && allowUserProviders;
  const showFooterProbe = isAdminArea ? system.length > 0 : personal.length > 0;

  const renderCard = (p: LLMProvider, canEdit: boolean) => (
    <ProviderCard
      key={p.id}
      provider={p}
      status={store.status[p.id]}
      expanded={expandedId === p.id}
      canEdit={canEdit}
      credentialStoreMode={credentialStoreMode}
      onToggle={() => setExpandedId((cur) => (cur === p.id ? null : p.id))}
      onProbe={() => void store.probe(p.id, { force: true })}
    />
  );

  return (
    <div className="providers-manager">
      {!isAdminArea && (
        <div className="providers-intro">
          System providers are managed by the administrator and listed here with their last known status.
        </div>
      )}

      {store.loadError && <div className="auth-alert auth-alert-error">{store.loadError}</div>}
      {store.loading && store.providers.length === 0 && (
        <div className="ui-empty-state ui-empty-state--left">Loading providers…</div>
      )}

      <section>
        <div className="providers-section-title">
          <span className="providers-section-heading">
            <span>System providers</span>
            {isAdminArea && (
              <InfoTooltip
                placement="bottom"
                align="left"
                text="Providers supply LLM inference endpoints or browser runtimes. Configure connections here, then assign models to roles in the Models tab."
              />
            )}
          </span>
          {isAdminArea && (
            <button
              type="button"
              className="btn btn-sm btn-amber"
              onClick={() => setAdding(true)}
              disabled={adding}
            >
              <Plus size={13} /> Add provider
            </button>
          )}
        </div>
        {adding && isAdminArea && (
          <div className="provider-card expanded">
            <ProviderEditor
              mode="create"
              scope="system"
              credentialStoreMode={credentialStoreMode}
              onDone={() => setAdding(false)}
            />
          </div>
        )}
        {system.length === 0 && !store.loading && (
          <div className="ui-empty-state ui-empty-state--left">
            {isAdminArea
              ? "No system providers are configured yet. Add one here, then assign it to roles in the Models tab."
              : "No system providers are configured yet."}
          </div>
        )}
        {isAdminArea
          ? system.map((p) => renderCard(p, true))
          : system.map((p) => (
              <div key={p.id} className="provider-card provider-card--readonly">
                <div className="provider-card-header">
                  <ProviderChip providerId={p.id} />
                  {!p.is_enabled && <span className="provider-flag">Disabled</span>}
                </div>
              </div>
            ))}
      </section>

      {!isAdminArea && (
        <section>
          <div className="providers-section-title">
            <span>Your personal providers</span>
            {canAddPersonal && (
              <button
                type="button"
                className="btn btn-sm btn-amber"
                onClick={() => setAdding(true)}
                disabled={adding}
              >
                <Plus size={13} /> Add provider
              </button>
            )}
          </div>
          {!allowUserProviders && (
            <div className="provider-note">
              The administrator has not enabled personal providers. You can use the system providers above.
            </div>
          )}
          {adding && canAddPersonal && (
            <div className="provider-card expanded">
              <ProviderEditor
                mode="create"
                scope="user"
                credentialStoreMode={credentialStoreMode}
                onDone={() => setAdding(false)}
              />
            </div>
          )}
          {allowUserProviders && personal.length === 0 && !adding && (
            <div className="ui-empty-state ui-empty-state--left">
              You have no personal providers. Add OpenRouter, AI Horde, your own Ollama (Browser Relay), or
              WebGPU (zero install).
            </div>
          )}
          {personal.map((p) => renderCard(p, true))}
        </section>
      )}

      {showFooterProbe && (
        <div className="providers-footer-actions">
          <button type="button" className="btn btn-sm" onClick={() => void store.probeAll({ force: true })}>
            <RefreshCw size={13} /> {isAdminArea ? "Check all" : "Check mine"}
          </button>
        </div>
      )}
    </div>
  );
};
