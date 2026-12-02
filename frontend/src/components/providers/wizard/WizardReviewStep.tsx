import React from "react";
import { AlertTriangle, Check, Download, Loader2, Sliders } from "lucide-react";
import type { WebGpuProgress } from "../../../local/types";
import type { PromptCacheTtl } from "../../../types";
import type { BudgetPresetValues, WizardDispatchMode, WizardScope } from "./wizardTypes";

export interface WizardReviewStepProps {
  mode: "review" | "done";
  scope: WizardScope;
  actorProviderLabel: string;
  actorModel: string;
  actorContextCapLabel: string | null;
  actorPromptCacheTtl?: PromptCacheTtl;
  clerkMirrorsActor: boolean;
  clerkProviderLabel: string;
  clerkModel: string;
  clerkRunOnCpu: boolean;
  dispatchMode: WizardDispatchMode;
  hybridDispatchForcedSequential: boolean;
  budgetPreset: BudgetPresetValues;
  budgetsCustomized: boolean;
  applyBudgets: boolean;
  routingEnabled: boolean;
  pauseRouting: boolean;
  onChangeApplyBudgets: (val: boolean) => void;
  onChangePauseRouting: (val: boolean) => void;
  // Done screen props
  isWebGpu: boolean;
  webgpuAlreadyLoaded: boolean;
  webgpuProgress: WebGpuProgress | null;
  preloadingWebGpu: boolean;
  preloadError: string | null;
  onPreloadWebGpu: () => void;
  onDone: () => void;
  onFineTuneInModels: () => void;
}

export const WizardReviewStep: React.FC<WizardReviewStepProps> = ({
  mode,
  scope,
  actorProviderLabel,
  actorModel,
  actorContextCapLabel,
  actorPromptCacheTtl = "off",
  clerkMirrorsActor,
  clerkProviderLabel,
  clerkModel,
  clerkRunOnCpu,
  dispatchMode,
  hybridDispatchForcedSequential,
  budgetPreset,
  budgetsCustomized,
  applyBudgets,
  routingEnabled,
  pauseRouting,
  onChangeApplyBudgets,
  onChangePauseRouting,
  isWebGpu,
  webgpuAlreadyLoaded,
  webgpuProgress,
  preloadingWebGpu,
  preloadError,
  onPreloadWebGpu,
  onDone,
  onFineTuneInModels,
}) => {
  if (mode === "done") {
    const pct = webgpuProgress ? Math.round(webgpuProgress.progress * 100) : null;
    return (
      <div className="wizard-done-view">
        <div className="wizard-done-badge">
          <Check size={24} />
        </div>
        <h3 className="wizard-done-title">You&apos;re all set!</h3>
        <p className="wizard-done-subtitle">
          Saved <strong>{actorModel}</strong> ({actorProviderLabel}) for Storyteller and{" "}
          <strong>{clerkMirrorsActor ? "Same as Storyteller" : `${clerkModel} (${clerkProviderLabel})`}</strong>{" "}
          for Assistant.
        </p>

        {isWebGpu && !webgpuAlreadyLoaded && (
          <div className="wizard-done-preload-box">
            <div className="wizard-done-preload-row">
              <div>
                <div className="wizard-reuse-title">Optional: Pre-download browser model now</div>
                <div className="form-hint">
                  Caches weights in your browser now so your first story turn starts right away.
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm btn-purple"
                disabled={preloadingWebGpu || Boolean(webgpuProgress)}
                onClick={onPreloadWebGpu}
              >
                {preloadingWebGpu || webgpuProgress ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Download size={13} />
                )}
                <span>
                  {preloadingWebGpu || webgpuProgress ? "Downloading…" : "Pre-download model now"}
                </span>
              </button>
            </div>
            {webgpuProgress && (
              <div className="wizard-preload-progress">
                <div className="wizard-preload-bar">
                  <div className="wizard-preload-fill" style={{ width: `${pct ?? 0}%` }} />
                </div>
                <div className="form-hint">
                  {pct}% — {webgpuProgress.text}
                </div>
              </div>
            )}
            {preloadError && (
              <div className="auth-alert auth-alert-error" role="alert">
                <AlertTriangle size={14} />
                <span>{preloadError}</span>
              </div>
            )}
          </div>
        )}

        <div className="wizard-done-actions">
          <button type="button" className="btn btn-amber" onClick={onDone}>
            <Check size={14} />
            <span>Done</span>
          </button>
          <button type="button" className="btn" onClick={onFineTuneInModels}>
            <Sliders size={14} />
            <span>Fine-tune in Models</span>
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="wizard-step-body">
      <div className="wizard-step-intro">
        <h3 className="wizard-step-title">Review &amp; Apply Setup</h3>
        <p className="wizard-step-subtitle">
          Existing providers remain intact—you can switch back or adjust anything later in Models.
        </p>
      </div>

      <div className="wizard-review-table">
        <div className="wizard-review-row">
          <span className="wizard-review-key">Applies To</span>
          <span className="wizard-review-val">
            {scope === "user" ? "Personal Profile (BYOP)" : "System Defaults (Admin)"}
          </span>
        </div>
        <div className="wizard-review-row">
          <span className="wizard-review-key">Storyteller (Primary)</span>
          <span className="wizard-review-val wizard-review-mono">
            {actorModel}{" "}
            <span className="form-hint">
              ({actorProviderLabel}
              {actorContextCapLabel ? ` · ${actorContextCapLabel}` : ""}
              {actorPromptCacheTtl !== "off" ? ` · Claude cache: ${actorPromptCacheTtl}` : ""})
            </span>
          </span>
        </div>
        <div className="wizard-review-row">
          <span className="wizard-review-key">Assistant (Auxiliary)</span>
          <span className="wizard-review-val wizard-review-mono">
            {clerkMirrorsActor
              ? "Same as Storyteller (Mirrored)"
              : `${clerkModel} (${clerkProviderLabel}${clerkRunOnCpu ? " · CPU" : ""})`}
          </span>
        </div>
        {scope === "system" && (
          <div className="wizard-review-row">
            <span className="wizard-review-key">Turn Dispatch Mode</span>
            <span className="wizard-review-val">
              {dispatchMode === "parallel" ? "Parallel (Cloud concurrent)" : "Sequential (One agent at a time)"}
              {hybridDispatchForcedSequential && (
                <span className="form-hint"> — set to Sequential for local Assistant GPU safety</span>
              )}
            </span>
          </div>
        )}
        <div className="wizard-review-row">
          <span className="wizard-review-key">Memory Search (Vectors)</span>
          <span className="wizard-review-val">Built-in semantic vectors (unchanged)</span>
        </div>
      </div>

      <label className="wizard-review-check-card">
        <input
          type="checkbox"
          checked={applyBudgets}
          onChange={(e) => onChangeApplyBudgets(e.target.checked)}
        />
        <div>
          <div className="wizard-reuse-title">Apply recommended memory &amp; output budgets</div>
          <div className="form-hint">
            {budgetPreset.label}
            {budgetsCustomized &&
              " — unchecked by default because your current budgets were customized."}
          </div>
        </div>
      </label>

      {routingEnabled && (
        <div className="provider-warning" role="status">
          <AlertTriangle size={14} />
          <div>
            <div>
              <strong>Situational Model Routing is currently enabled.</strong> Active routing rules
              may override these default models during matching turns.
            </div>
            <label className="provider-inline-check" style={{ marginTop: 6 }}>
              <input
                type="checkbox"
                checked={pauseRouting}
                onChange={(e) => onChangePauseRouting(e.target.checked)}
              />
              <span>Pause Situational Model Routing so these models take effect immediately</span>
            </label>
          </div>
        </div>
      )}
    </div>
  );
};
