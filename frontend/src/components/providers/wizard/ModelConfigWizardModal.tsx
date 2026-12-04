import React from "react";
import { AlertTriangle, Check, Loader2, Sparkles, X } from "lucide-react";
import { isClaudeModelId } from "../../../local/remoteProviderDriver";
import type {
  AppSettings,
  ProfileModelSettingsResponse,
  ProviderCredentialStoreMode,
  SettingsUpdateResponse,
} from "../../../types";
import { useModelConfigWizard } from "./useModelConfigWizard";
import { WizardConnectStep } from "./WizardConnectStep";
import { WizardHostingStep } from "./WizardHostingStep";
import { WizardModelsStep } from "./WizardModelsStep";
import { BUDGET_PRESETS, getCloudProviderPreset } from "./wizardPresets";
import { WizardReviewStep } from "./WizardReviewStep";
import type { WizardScope, WizardStepId } from "./wizardTypes";

export interface ModelConfigWizardModalProps {
  scope: WizardScope;
  singleUserMode?: boolean;
  credentialStoreMode?: ProviderCredentialStoreMode;
  appSettings?: AppSettings | null;
  profileSettings?: ProfileModelSettingsResponse | null;
  initialStep?: WizardStepId;
  onAdminApplied?: (updated: SettingsUpdateResponse) => void;
  onProfileApplied?: (updated: ProfileModelSettingsResponse) => void;
  onFineTuneModels?: () => void;
  onClose: () => void;
}

export const ModelConfigWizardModal: React.FC<ModelConfigWizardModalProps> = ({
  scope,
  singleUserMode = false,
  credentialStoreMode = "prefer_server",
  appSettings = null,
  profileSettings = null,
  initialStep = "hosting",
  onAdminApplied,
  onProfileApplied,
  onFineTuneModels,
  onClose,
}) => {
  const w = useModelConfigWizard({
    scope,
    credentialStoreMode,
    appSettings,
    profileSettings,
    initialStep,
    onAdminApplied,
    onProfileApplied,
    onClose,
  });

  const {
    activeActorSource,
    activeClerkSource,
    actorType,
    recommendedDispatch,
    budgetProfile,
    routingEnabled,
    actorContextCapLabel,
  } = w.reviewSummary;

  return (
    <div className="modal-backdrop wizard-backdrop">
      <div
        ref={w.dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={w.titleId}
        tabIndex={-1}
        className="modal-panel wizard-modal-panel"
      >
        <div className="modal-header">
          <span id={w.titleId} className="wizard-header-title">
            <Sparkles size={17} color="var(--accent-violet)" />
            <span>Guided Model Setup</span>
            <span className="scope-badge scope-badge--system">
              {scope === "user" ? "Personal (BYOP)" : "Admin (System)"}
            </span>
          </span>
          <button
            type="button"
            className="btn"
            aria-label="Close Guided Setup"
            onClick={onClose}
            disabled={w.applying}
          >
            <X size={15} />
          </button>
        </div>

        {w.step !== "done" && (
          <div className="wizard-stepper" aria-label="Setup steps">
            {w.steps.map((s, idx) => {
              const currentIdx = w.steps.findIndex((item) => item.id === w.step);
              const isActive = s.id === w.step;
              const isCompleted = currentIdx > idx;
              return (
                <React.Fragment key={s.id}>
                  {idx > 0 && <span className="wizard-stepper-sep">→</span>}
                  <span
                    className={`wizard-step-pill${
                      isActive ? " is-active" : isCompleted ? " is-done" : ""
                    }`}
                  >
                    {s.label}
                  </span>
                </React.Fragment>
              );
            })}
          </div>
        )}

        <div className="modal-body wizard-modal-body">
          {w.applyError && (
            <div className="auth-alert auth-alert-error" role="alert">
              <AlertTriangle size={15} />
              <span>{w.applyError}</span>
            </div>
          )}

          {w.step === "hosting" && (
            <WizardHostingStep
              scope={scope}
              zeroInstall={w.zeroInstall}
              localSelected={w.localSelected}
              cloudSelected={w.cloudSelected}
              probingWebGpu={w.probingWebGpu}
              webgpuCapabilities={w.webgpuCapabilities}
              onSelectZeroInstall={w.handleSelectZeroInstall}
              onToggleLocal={w.handleToggleLocal}
              onToggleCloud={w.handleToggleCloud}
              onFallbackAiHorde={() => {
                w.cancelPendingLocalChecks();
                w.cancelPendingCloudChecks();
                w.setZeroInstall(false);
                w.setLocalSelected(false);
                w.setCloudSelected(true);
                w.setCloudPresetId("aihorde");
                w.setReuseCloud(true);
                w.setSelectedExistingCloudId(null);
                w.setReusedCloudProbeOverride(null);
                w.setCloudUrl("https://oai.stablehorde.net/v1");
                w.setCloudToken("");
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setPromptCacheTtl("off");
                w.setStep("connect_cloud");
              }}
              onFallbackCloud={() => {
                w.cancelPendingLocalChecks();
                w.cancelPendingCloudChecks();
                w.setZeroInstall(false);
                w.setLocalSelected(false);
                w.setCloudSelected(true);
                w.setCloudPresetId("openrouter");
                w.setReuseCloud(true);
                w.setSelectedExistingCloudId(null);
                w.setReusedCloudProbeOverride(null);
                w.setCloudUrl("https://openrouter.ai/api/v1");
                w.setCloudToken("");
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setPromptCacheTtl("off");
                w.setStep("connect_cloud");
              }}
            />
          )}

          {w.step === "connect_local" && (
            <WizardConnectStep
              mode="local"
              scope={scope}
              daemonId={w.daemonId}
              placement={w.localPlacement}
              url={w.localUrl}
              matchingExisting={w.matchingExistingLocal}
              matchingProviders={w.matchingLocalProviders}
              existingHealth={w.localExistingHealth}
              reuseExisting={w.reuseLocal}
              testing={w.testingLocal}
              recheckingExisting={w.recheckingExistingLocal}
              probeResult={w.localProbe}
              onSelectDaemon={w.handleSelectDaemon}
              onChangePlacement={w.handleChangePlacement}
              onChangeUrl={(nextUrl) => {
                w.cancelPendingLocalChecks();
                w.setLocalUrl(nextUrl);
                w.setLocalProbe(null);
                w.setLocalSnapshot(null);
                if (!w.cloudSelected || !w.cloudSnapshot) {
                  w.setPromptCacheTtl("off");
                }
              }}
              onChangeReuseExisting={(reuse) => {
                w.cancelPendingLocalChecks();
                w.setReuseLocal(reuse);
                w.setReusedLocalProbeOverride(null);
                w.setLocalProbe(null);
                w.setLocalSnapshot(null);
                if (reuse) {
                  w.setLocalUrl(w.matchingExistingLocal?.base_url || w.localDaemonPreset.defaultUrl);
                } else {
                  w.setLocalUrl("");
                }
                if (!w.cloudSelected || !w.cloudSnapshot) {
                  w.setPromptCacheTtl(
                    reuse && w.matchingExistingLocal && w.effectiveLocalType === "openai_compat"
                      ? w.matchingExistingLocal.prompt_cache_ttl ?? "off"
                      : "off"
                  );
                }
              }}
              onSelectExistingProvider={(id) => {
                w.cancelPendingLocalChecks();
                w.setSelectedExistingLocalId(id);
                w.setReusedLocalProbeOverride(null);
                w.setLocalProbe(null);
                w.setLocalSnapshot(null);
              }}
              onRecheckExisting={() => {
                if (w.matchingExistingLocal) {
                  void w.handleRecheckExistingLocal(w.matchingExistingLocal);
                }
              }}
              onTestConnection={() => void w.handleTestLocal()}
            />
          )}

          {w.step === "connect_cloud" && (
            <WizardConnectStep
              mode="cloud"
              scope={scope}
              credentialStoreMode={credentialStoreMode}
              presetId={w.cloudPresetId}
              url={w.cloudUrl}
              token={w.cloudToken}
              storeInBrowser={w.cloudStoreInBrowser}
              hasSavedBrowserVaultKey={w.hasSavedBrowserVaultKey}
              matchingExisting={w.matchingExistingCloud}
              matchingProviders={w.matchingCloudProviders}
              existingHealth={w.cloudExistingHealth}
              allowAuthRecovery={w.allowCloudAuthRecovery}
              reuseExisting={w.reuseCloud}
              testing={w.testingCloud}
              recheckingExisting={w.recheckingExistingCloud}
              probeResult={w.cloudProbe}
              onSelectPreset={(id) => {
                const preset = getCloudProviderPreset(id);
                w.cancelPendingCloudChecks();
                w.setCloudPresetId(id);
                w.setReuseCloud(true);
                w.setSelectedExistingCloudId(null);
                w.setReusedCloudProbeOverride(null);
                w.setCloudUrl(preset.defaultUrl);
                w.setCloudToken("");
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setPromptCacheTtl("off");
              }}
              onChangeUrl={(nextUrl) => {
                w.cancelPendingCloudChecks();
                w.setCloudUrl(nextUrl);
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setPromptCacheTtl("off");
              }}
              onChangeToken={(nextToken) => {
                w.cancelPendingCloudChecks();
                w.setCloudToken(nextToken);
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
              }}
              onChangeStoreInBrowser={(val) => {
                w.cancelPendingCloudChecks();
                w.userTouchedStoreInBrowserRef.current = true;
                w.setCloudStoreInBrowser(val);
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
              }}
              onChangeReuseExisting={(reuse) => {
                w.cancelPendingCloudChecks();
                w.setReuseCloud(reuse);
                w.setReusedCloudProbeOverride(null);
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setCloudToken("");
                w.setCloudUrl(
                  reuse && w.matchingExistingCloud?.base_url
                    ? w.matchingExistingCloud.base_url
                    : w.cloudPreset.defaultUrl
                );
                w.setPromptCacheTtl(
                  reuse && w.matchingExistingCloud
                    ? w.matchingExistingCloud.prompt_cache_ttl ?? "off"
                    : "off"
                );
              }}
              onSelectExistingProvider={(id) => {
                w.cancelPendingCloudChecks();
                w.setSelectedExistingCloudId(id);
                w.setReusedCloudProbeOverride(null);
                w.setCloudProbe(null);
                w.setCloudSnapshot(null);
                w.setCloudToken("");
              }}
              onRecheckExisting={() => {
                if (w.matchingExistingCloud) {
                  void w.handleRecheckExistingCloud(w.matchingExistingCloud);
                }
              }}
              onTestConnection={() => void w.handleTestCloud()}
            />
          )}

          {w.step === "models" && (
            <WizardModelsStep
              scope={scope}
              singleUserMode={singleUserMode}
              zeroInstall={w.zeroInstall}
              webgpuCapabilities={w.webgpuCapabilities}
              localSnapshot={w.effectiveLocalSnapshot}
              cloudSnapshot={w.effectiveCloudSnapshot}
              healthyOllamaProviders={w.healthyOllamaProviders}
              selectedHealthyOllamaId={w.selectedHealthyOllama?.id ?? null}
              healthyOllamaModels={w.healthyOllamaModels}
              healthyOllamaModelsInfo={w.healthyOllamaModelsInfo}
              actorModel={w.actorModel}
              clerkModel={w.clerkModel}
              assistantMode={w.assistantMode}
              clerkRunOnCpu={w.clerkRunOnCpu}
              promptCacheTtl={w.promptCacheTtl}
              recheckingLocal={w.recheckingLocal}
              onChangeActorModel={(m) => {
                w.setActorModel(m);
                if (w.assistantMode === "mirror") w.setClerkModel(m);
              }}
              onChangeClerkModel={w.setClerkModel}
              onChangeAssistantMode={w.handleSelectAssistantMode}
              onSelectHealthyOllamaId={w.handleSelectHealthyOllama}
              onChangeClerkRunOnCpu={w.setClerkRunOnCpu}
              onChangePromptCacheTtl={w.setPromptCacheTtl}
              onRecheckLocalModels={(id) => void w.handleRecheckLocalModels(id)}
              onAddLocalAssistant={() => {
                w.cancelPendingLocalChecks();
                w.setLocalSelected(true);
                w.setLocalSkipped(false);
                w.handleSelectDaemon("ollama");
                w.handleChangePlacement(scope === "system" ? "server" : "browser");
                w.setLocalUrl("http://localhost:11434");
                w.setStep("connect_local");
              }}
            />
          )}

          {(w.step === "review" || w.step === "done") && (
            <WizardReviewStep
              mode={w.step}
              scope={scope}
              actorProviderLabel={activeActorSource?.providerName ?? "WebGPU"}
              actorModel={w.actorModel}
              actorContextCapLabel={actorContextCapLabel}
              actorPromptCacheTtl={
                (actorType === "openrouter" || actorType === "openai_compat") &&
                isClaudeModelId(w.actorModel)
                  ? w.promptCacheTtl
                  : "off"
              }
              clerkMirrorsActor={w.assistantMode === "mirror"}
              clerkProviderLabel={activeClerkSource?.providerName ?? ""}
              clerkModel={w.clerkModel}
              clerkRunOnCpu={w.clerkRunOnCpu}
              dispatchMode={recommendedDispatch}
              hybridDispatchForcedSequential={
                Boolean(w.effectiveCloudSnapshot) &&
                w.assistantMode === "hybrid_local" &&
                recommendedDispatch === "sequential"
              }
              budgetPreset={BUDGET_PRESETS[budgetProfile]}
              budgetsCustomized={w.initialBudgetsCustomized}
              applyBudgets={w.applyBudgets}
              routingEnabled={routingEnabled}
              pauseRouting={w.pauseRouting}
              onChangeApplyBudgets={(val) => {
                w.userTouchedApplyBudgetsRef.current = true;
                w.setApplyBudgets(val);
              }}
              onChangePauseRouting={w.setPauseRouting}
              isWebGpu={actorType === "webgpu"}
              webgpuAlreadyLoaded={w.relay?.webgpuLoadedModel === w.actorModel}
              webgpuProgress={w.relay?.webgpuProgress ?? null}
              preloadingWebGpu={w.preloadingWebGpu}
              preloadError={w.preloadError}
              onPreloadWebGpu={() => void w.handlePreloadWebGpu()}
              onDone={onClose}
              onFineTuneInModels={() => {
                onClose();
                onFineTuneModels?.();
              }}
            />
          )}
        </div>

        {w.step !== "done" && (
          <div className="wizard-modal-footer">
            <div className="wizard-footer-left">
              <button
                type="button"
                className="btn"
                onClick={w.handleBack}
                disabled={w.applying}
              >
                {w.step === "hosting" ? "Cancel" : "← Back"}
              </button>
              {w.step === "hosting" && (
                <button
                  type="button"
                  className="wizard-text-link"
                  onClick={onClose}
                  disabled={w.applying}
                >
                  Configure manually
                </button>
              )}
              {w.step === "connect_local" && w.cloudSelected && (
                <button
                  type="button"
                  className="wizard-text-link"
                  onClick={() => {
                    w.cancelPendingLocalChecks();
                    w.setLocalSkipped(true);
                    w.setLocalProbe(null);
                    w.setLocalSnapshot(null);
                    w.setStep("connect_cloud");
                  }}
                >
                  Skip local and continue with Cloud only →
                </button>
              )}
            </div>
            <button
              type="button"
              className="btn btn-amber"
              disabled={!w.canAdvanceCurrentStep || w.applying}
              onClick={w.step === "review" ? () => void w.handleApply() : () => void w.handleNext()}
            >
              {w.applying ? (
                <span>Applying…</span>
              ) : (w.step === "connect_local" && w.testingLocal) ||
                (w.step === "connect_cloud" && w.testingCloud) ? (
                <>
                  <Loader2 size={14} className="spin" />
                  <span>Testing…</span>
                </>
              ) : w.step === "review" ? (
                <>
                  <Check size={14} />
                  <span>Apply Setup</span>
                </>
              ) : (
                <span>Continue →</span>
              )}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
