import React from "react";
import { Settings, Sparkles } from "lucide-react";
import type {
  ProseAutoSensitivity,
  ProseFindingImpactItem,
} from "../../../types";
import {
  type ActorSamplerContext,
  formatBeforeAfterRate,
  getImpactStatusLabel,
  getImpactVerdictMeta,
  resolveActorSamplerCta,
} from "../proseDiagnosticsHelpers";

export interface ProseGuidanceImpactPanelProps {
  impacts: readonly ProseFindingImpactItem[];
  onOpenSettings?: () => void;
  actorSamplerContext?: ActorSamplerContext | null;
  autoModeEnabled?: boolean;
  autoSensitivity?: ProseAutoSensitivity;
  isUpdatingAutoSettings?: boolean;
  onEnableAutoMode?: () => void;
  onUpgradeAutoSensitivity?: () => void;
}

export const ProseGuidanceImpactPanel: React.FC<
  ProseGuidanceImpactPanelProps
> = ({
  impacts,
  onOpenSettings,
  actorSamplerContext = null,
  autoModeEnabled = false,
  autoSensitivity = "balanced",
  isUpdatingAutoSettings = false,
  onEnableAutoMode,
  onUpgradeAutoSensitivity,
}) => {
  if (!impacts || impacts.length === 0) return null;

  const lowEffectCta = resolveActorSamplerCta({
    actorContext: actorSamplerContext,
    autoModeEnabled,
    autoSensitivity,
    hasOnOpenSettings: Boolean(onOpenSettings),
    hasOnEnableAutoMode: Boolean(onEnableAutoMode),
    hasOnUpgradeSensitivity: Boolean(onUpgradeAutoSensitivity),
  });

  return (
    <div className="prose-impact-section">
      <div className="prose-diag-section-title">
        Guidance Effectiveness ({impacts.length})
      </div>
      <div className="prose-impact-list">
        {impacts.map((item) => {
          const verdictMeta = getImpactVerdictMeta(item.verdict);
          const statusLabel = getImpactStatusLabel(
            item.status,
            item.cooldown_remaining_turns
          );
          return (
            <div key={item.hint_id} className="prose-impact-card">
              <div className="prose-impact-card-top">
                <div className="prose-impact-term">
                  <span
                    className={`prose-guidance-source-tag${
                      item.source === "auto" ? " is-auto" : ""
                    }`}
                  >
                    {item.source === "auto" ? "Auto" : "Manual"}
                  </span>
                  <span className="prose-impact-label">{item.label}</span>
                  <span
                    className={`prose-impact-status is-${item.status}`}
                  >
                    {statusLabel}
                  </span>
                </div>
                <span
                  className={`prose-impact-verdict ${verdictMeta.className}`}
                >
                  {verdictMeta.label}
                </span>
              </div>

              <div className="prose-impact-meta">
                <span>{formatBeforeAfterRate(item)}</span>
                {item.guided_turn_depths.length > 0 && (
                  <span>
                    Guided on {item.guided_turn_depths.length} turn
                    {item.guided_turn_depths.length === 1 ? "" : "s"}
                  </span>
                )}
                {item.verdict === "low_effect" && lowEffectCta && (
                  <>
                    {lowEffectCta.kind === "open_settings" && onOpenSettings && (
                      <button
                        type="button"
                        className="prose-impact-samplers-btn"
                        onClick={onOpenSettings}
                      >
                        <Settings size={11} aria-hidden="true" />
                        <span>{lowEffectCta.label}</span>
                      </button>
                    )}
                    {lowEffectCta.kind === "enable_auto" && onEnableAutoMode && (
                      <button
                        type="button"
                        className="prose-impact-samplers-btn"
                        disabled={isUpdatingAutoSettings}
                        onClick={onEnableAutoMode}
                      >
                        <Sparkles size={11} aria-hidden="true" />
                        <span>{lowEffectCta.label}</span>
                      </button>
                    )}
                    {lowEffectCta.kind === "upgrade_sensitivity" &&
                      onUpgradeAutoSensitivity && (
                        <button
                          type="button"
                          className="prose-impact-samplers-btn"
                          disabled={isUpdatingAutoSettings}
                          onClick={onUpgradeAutoSensitivity}
                        >
                          <Sparkles size={11} aria-hidden="true" />
                          <span>{lowEffectCta.label}</span>
                        </button>
                      )}
                    {lowEffectCta.kind === "unsupported_note" && (
                      <span className="prose-impact-unsupported-note">
                        <span>{lowEffectCta.label}</span>
                        {lowEffectCta.settingsActionLabel && onOpenSettings && (
                          <button
                            type="button"
                            className="prose-impact-settings-link"
                            onClick={onOpenSettings}
                          >
                            {lowEffectCta.settingsActionLabel}
                          </button>
                        )}
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
