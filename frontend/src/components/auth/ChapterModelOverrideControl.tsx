import React from "react";
import type { ModelProfile } from "../../types";
import { ModelPicker } from "../models/ModelPicker";

export interface ChapterModelOverrideControlProps {
  idPrefix: string;
  value: ModelProfile | null | undefined;
  fallbackProfile: ModelProfile;
  systemOnly?: boolean;
  disabled?: boolean;
  labelAction?: React.ReactNode;
  onChange: (next: ModelProfile | null) => void;
}

export const ChapterModelOverrideControl: React.FC<ChapterModelOverrideControlProps> = ({
  idPrefix,
  value,
  fallbackProfile,
  systemOnly = false,
  disabled = false,
  labelAction,
  onChange,
}) => {
  const isEnabled = value != null;

  const handleToggle = (checked: boolean) => {
    if (disabled) return;
    if (!checked) {
      onChange(null);
      return;
    }
    onChange({
      ...fallbackProfile,
      context_size: null,
    });
  };

  return (
    <div className="form-group">
      <div className="behavior-field-label-row">
        <label className="provider-inline-check" style={{ fontSize: "0.82rem", marginTop: 0 }}>
          <input
            id={`${idPrefix}-chapter-model-toggle`}
            type="checkbox"
            checked={isEnabled}
            disabled={disabled}
            onChange={(e) => handleToggle(e.target.checked)}
          />
          <span>Use dedicated Chapter Novelization model</span>
        </label>
        {labelAction}
      </div>

      {isEnabled && value && (
        <div style={{ marginTop: 6 }}>
          <ModelPicker
            role={`${idPrefix}-chapter-actor`}
            value={{
              providerId: value.provider_id ?? null,
              model: value.model,
            }}
            onChange={(sel) =>
              onChange({
                ...value,
                provider_id: sel.providerId,
                model: sel.model,
              })
            }
            modelKind="chat"
            systemOnly={systemOnly}
            disabled={disabled}
          />
        </div>
      )}

      <div className="form-hint" style={{ fontSize: "0.7rem" }}>
        {isEnabled
          ? "Used for Chapter Novelization whenever no Situational Model Routing rule matches (or when routing is disabled). Active content routing rules still take precedence."
          : "Inherits your Primary Prose (Actor) model. Enable to use a separate model specifically for synthesizing chapters."}
      </div>
    </div>
  );
};
