import React, { useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  Eye,
  FileText,
  Lock,
  RotateCcw,
} from "lucide-react";
import type { PromptMetadata } from "../../types";
import type { StructuralWarningSummary } from "../../utils/promptGovernance";
import { InfoTooltip } from "../shared/InfoTooltip";

export interface PromptTemplateCardProps {
  meta: PromptMetadata;
  value: string;
  defaultValue: string;
  isExpanded: boolean;
  onToggleExpand: () => void;
  readOnly: boolean;
  isSaving?: boolean;
  isDirty?: boolean;
  justSaved?: boolean;
  isModified?: boolean;
  isLockedByPolicy?: boolean;
  isInactiveOverride?: boolean;
  storedInactiveValue?: string;
  warnings: StructuralWarningSummary;
  onChange?: (nextVal: string) => void;
  onSave?: () => void;
  onDiscard?: () => void;
  onResetToDefault?: () => void;
  showViewDefaultToggle?: boolean;
}

export const PromptTemplateCard: React.FC<PromptTemplateCardProps> = ({
  meta,
  value,
  defaultValue,
  isExpanded,
  onToggleExpand,
  readOnly,
  isSaving = false,
  isDirty = false,
  justSaved = false,
  isModified = false,
  isLockedByPolicy = false,
  isInactiveOverride = false,
  storedInactiveValue,
  warnings,
  onChange,
  onSave,
  onDiscard,
  onResetToDefault,
  showViewDefaultToggle = false,
}) => {
  const [viewMode, setViewMode] = useState<"active" | "stored">("active");
  const [showDefaultRef, setShowDefaultRef] = useState(false);

  const hasMissingTags = warnings.missingTags.length > 0;
  const hasMissingVars = warnings.missingVariables.length > 0;
  const hasAnyWarning = hasMissingTags || hasMissingVars;

  const displayedValue =
    isInactiveOverride && viewMode === "stored" && storedInactiveValue !== undefined
      ? storedInactiveValue
      : value;

  return (
    <div className="prompt-template-card">
      <div
        onClick={onToggleExpand}
        className={`prompt-template-card-header ${isExpanded ? "is-expanded" : ""}`}
      >
        <div className="prompt-template-card-title-wrap">
          <FileText size={16} style={{ color: "var(--text-secondary)", flexShrink: 0 }} />
          <div>
            <div className="prompt-template-card-title-row">
              <span>{meta.title}</span>
              {meta.description && (
                <InfoTooltip align="left" text={meta.description} />
              )}

              {isModified && (
                <span
                  className="ui-pill ui-pill--xs ui-pill--square ui-pill--cyan"
                  title="Overridden from Factory Default"
                >
                  Modified
                </span>
              )}

              {isLockedByPolicy && !isInactiveOverride && (
                <span
                  className="ui-pill ui-pill--xs ui-pill--square"
                  title="Server policy restricts editing this category to administrators"
                >
                  <Lock size={11} /> Locked
                </span>
              )}

              {isInactiveOverride && (
                <span
                  className="ui-pill ui-pill--xs ui-pill--square ui-pill--amber"
                  title="This custom override is ignored at runtime under server policy; Factory Default runs instead"
                >
                  <Lock size={11} /> Inactive by server policy (using Default at runtime)
                </span>
              )}

              {isDirty && (
                <span
                  className="ui-pill ui-pill--xs ui-pill--square ui-pill--amber"
                  title="This prompt has unsaved changes"
                >
                  Unsaved edits
                </span>
              )}

              {justSaved && (
                <span
                  className="ui-pill ui-pill--xs ui-pill--square ui-pill--emerald ui-pill--fade"
                  title="Changes saved successfully"
                >
                  <Check size={12} /> Saved
                </span>
              )}
            </div>
            <div className="prompt-template-card-key">
              Key: <code>{meta.key}</code>
            </div>
          </div>
        </div>

        <div className="prompt-template-card-right">
          {hasAnyWarning && (
            <span className="prompt-template-warning-pill">
              <AlertTriangle size={12} />
              {hasMissingTags ? "Missing required token" : "Missing placeholder"}
            </span>
          )}
          {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </div>
      </div>

      {isExpanded && (
        <div className="prompt-template-card-body">
          {isInactiveOverride && (
            <div className="prompt-inactive-policy-banner">
              <div>
                <strong>Inactive custom override:</strong> Server policy currently restricts
                editing this category, so <strong>Factory Default</strong> is used during execution.
              </div>
              <div className="prompt-inactive-view-pills">
                <button
                  type="button"
                  className={`btn btn-ghost btn-xs ${viewMode === "active" ? "is-selected" : ""}`}
                  onClick={() => setViewMode("active")}
                >
                  Active at runtime (Default)
                </button>
                <button
                  type="button"
                  className={`btn btn-ghost btn-xs ${viewMode === "stored" ? "is-selected" : ""}`}
                  onClick={() => setViewMode("stored")}
                >
                  Stored in preset (Inactive)
                </button>
              </div>
            </div>
          )}

          {meta.available_variables.length > 0 && (
            <div className="prompt-vars-block">
              <span className="prompt-vars-label">Available Placeholders:</span>
              <div className="prompt-vars-list">
                {meta.available_variables.map((v) => (
                  <span key={v.name} title={v.description} className="prompt-var-chip">
                    {"{" + v.name + "}"}
                  </span>
                ))}
              </div>
            </div>
          )}

          {hasMissingTags && (
            <div className="prompt-structural-warning is-critical">
              Warning: Missing recommended token(s):{" "}
              <code>{warnings.missingTags.join(", ")}</code>. The output parser expects these XML or schema markers.
            </div>
          )}

          {hasMissingVars && (
            <div className="prompt-structural-warning is-amber">
              Warning: Missing expected template placeholder(s):{" "}
              <code>{warnings.missingVariables.map((v) => `{${v}}`).join(", ")}</code>. Runtime context may be omitted.
            </div>
          )}

          {showViewDefaultToggle && (
            <div className="prompt-ref-toolbar">
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => setShowDefaultRef((prev) => !prev)}
              >
                <Eye size={12} />
                <span>{showDefaultRef ? "Hide Factory Default" : "View Factory Default"}</span>
              </button>
            </div>
          )}

          {showViewDefaultToggle && showDefaultRef && (
            <div className="prompt-default-ref-box">
              <div className="prompt-default-ref-label">Factory Default Template (Read-Only)</div>
              <pre className="prompt-default-ref-pre">{defaultValue}</pre>
            </div>
          )}

          <textarea
            value={displayedValue}
            onChange={(e) => onChange?.(e.target.value)}
            readOnly={readOnly || isSaving || (isInactiveOverride && viewMode === "stored")}
            disabled={readOnly && !isInactiveOverride}
            rows={8}
            className={`prompt-template-textarea ${readOnly ? "is-readonly" : ""}`}
          />

          {!readOnly && (isDirty || (onResetToDefault && isModified)) && (
            <div className="prompt-editor-actions">
              {onResetToDefault && isModified && (
                <button
                  type="button"
                  className="btn btn-ghost btn-xs"
                  onClick={onResetToDefault}
                  disabled={isSaving}
                >
                  <RotateCcw size={13} />
                  <span>Reset to Default</span>
                </button>
              )}
              {isDirty && onDiscard && (
                <button
                  type="button"
                  className="btn btn-ghost btn-xs"
                  onClick={onDiscard}
                  disabled={isSaving}
                >
                  <RotateCcw size={13} />
                  <span>Discard</span>
                </button>
              )}
              {isDirty && onSave && (
                <button
                  type="button"
                  className="btn btn-amber btn-xs"
                  onClick={onSave}
                  disabled={isSaving}
                >
                  <Check size={13} />
                  <span>{isSaving ? "Saving..." : "Save changes"}</span>
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
