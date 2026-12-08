import React, { useCallback, useEffect, useRef, useState } from "react";
import { Plus, RefreshCw, Sparkles } from "lucide-react";
import type {
  AppSettings,
  LLMProvider,
  ProfileModelSettingsResponse,
  ProviderCredentialStoreMode,
  SettingsUpdateResponse,
} from "../../types";
import { InfoTooltip } from "../shared/InfoTooltip";
import { ProviderChip } from "./ProviderBadges";
import { ProviderCard } from "./ProviderCard";
import { ProviderEditor } from "./ProviderEditor";
import { useProviders } from "./ProvidersContext";
import { ModelConfigWizardModal } from "./wizard/ModelConfigWizardModal";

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
  singleUserMode?: boolean;
  initialOpenWizard?: boolean;
  wizardOpenExternal?: boolean;
  onWizardOpenChange?: (open: boolean) => void;
  onOpenModelsTab?: () => void;
  appSettingsForm?: AppSettings | null;
  onAdminSettingsApplied?: (updated: SettingsUpdateResponse) => void;
  profileSettings?: ProfileModelSettingsResponse | null;
  onProfileSettingsApplied?: (updated: ProfileModelSettingsResponse) => void;
}

/** Provider fleet management. */
export const ProvidersManager: React.FC<ProvidersManagerProps> = ({
  variant,
  allowUserProviders,
  credentialStoreMode = "prefer_server",
  singleUserMode = false,
  initialOpenWizard = false,
  wizardOpenExternal,
  onWizardOpenChange,
  onOpenModelsTab,
  appSettingsForm = null,
  onAdminSettingsApplied,
  profileSettings = null,
  onProfileSettingsApplied,
}) => {
  const store = useProviders();
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [internalWizardOpen, setInternalWizardOpen] = useState(() => Boolean(initialOpenWizard));
  const consumedInitialRef = useRef(false);

  const isControlled = wizardOpenExternal !== undefined;
  const wizardOpen = isControlled ? Boolean(wizardOpenExternal) : internalWizardOpen;

  const setWizardOpen = useCallback(
    (open: boolean) => {
      if (!isControlled) {
        setInternalWizardOpen(open);
      }
      onWizardOpenChange?.(open);
    },
    [isControlled, onWizardOpenChange]
  );

  useEffect(() => {
    if (initialOpenWizard && !consumedInitialRef.current) {
      consumedInitialRef.current = true;
      setWizardOpen(true);
    }
  }, [initialOpenWizard, setWizardOpen]);

  const isAdminArea = variant === "admin";
  const system = store.providers.filter((p) => p.scope === "system");
  const personal = store.providers.filter((p) => p.scope === "user");
  const canAddPersonal = !isAdminArea && allowUserProviders;
  const showFooterProbe = isAdminArea ? system.length > 0 : personal.length > 0;
  const canLaunchWizard = isAdminArea || canAddPersonal;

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
            <div className="providers-header-actions">
              <button
                type="button"
                className="btn btn-sm btn-purple"
                onClick={() => setWizardOpen(true)}
              >
                <Sparkles size={13} /> Help me choose
              </button>
              <button
                type="button"
                className="btn btn-sm btn-amber"
                onClick={() => setAdding(true)}
                disabled={adding}
              >
                <Plus size={13} /> Add provider
              </button>
            </div>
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
          <div className="ui-empty-state ui-empty-state--left providers-empty-stack">
            <span>
              {isAdminArea
                ? "No system providers are configured yet. Add one here, then assign it to roles in the Models tab."
                : "No system providers are configured yet."}
            </span>
            {isAdminArea && (
              <button
                type="button"
                className="btn btn-sm btn-purple"
                onClick={() => setWizardOpen(true)}
              >
                <Sparkles size={13} /> Help me choose
              </button>
            )}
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
              <div className="providers-header-actions">
                <button
                  type="button"
                  className="btn btn-sm btn-purple"
                  onClick={() => setWizardOpen(true)}
                >
                  <Sparkles size={13} /> Help me choose
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-amber"
                  onClick={() => setAdding(true)}
                  disabled={adding}
                >
                  <Plus size={13} /> Add provider
                </button>
              </div>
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
            <div className="ui-empty-state ui-empty-state--left providers-empty-stack">
              <span>
                You have no personal providers. Use guided setup or add OpenRouter, AI Horde, your
                own Ollama (Browser Relay), or WebGPU.
              </span>
              <button
                type="button"
                className="btn btn-sm btn-purple"
                onClick={() => setWizardOpen(true)}
              >
                <Sparkles size={13} /> Help me choose
              </button>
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

      {wizardOpen && canLaunchWizard && (
        <ModelConfigWizardModal
          scope={isAdminArea ? "system" : "user"}
          singleUserMode={singleUserMode}
          credentialStoreMode={credentialStoreMode}
          appSettings={appSettingsForm}
          profileSettings={profileSettings}
          onAdminApplied={(updated) => onAdminSettingsApplied?.(updated)}
          onProfileApplied={(updated) => onProfileSettingsApplied?.(updated)}
          onFineTuneModels={onOpenModelsTab}
          onClose={() => setWizardOpen(false)}
        />
      )}
    </div>
  );
};
