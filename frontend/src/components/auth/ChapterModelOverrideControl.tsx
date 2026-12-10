import React, { useEffect, useRef } from "react";
import type { ModelProfile } from "../../types";
import { cloneSamplers, getSamplerPresetLabel } from "../../utils/samplerPresets";
import { ModelPicker } from "../models/ModelPicker";
import {
  resolveModelReasoningEfforts,
  resolveModelSupportedParameters,
} from "../models/modelPickerLogic";
import { ProseSamplerControl } from "../models/ProseSamplerControl";
import { ReasoningEffortControl } from "../models/ReasoningEffortControl";
import { useProviders } from "../providers/ProvidersContext";

export interface ChapterModelOverrideControlProps {
  idPrefix: string;
  value: ModelProfile | null | undefined;
  fallbackProfile: ModelProfile;
  systemOnly?: boolean;
  disabled?: boolean;
  labelAction?: React.ReactNode;
  maxTokens?: number | null;
  onChange: (next: ModelProfile | null) => void;
  onSamplersValidityChange?: (valid: boolean) => void;
}

interface ChapterDedicatedModelFieldsProps {
  idPrefix: string;
  value: ModelProfile;
  systemOnly: boolean;
  disabled: boolean;
  maxTokens?: number | null;
  onChange: (next: ModelProfile | null) => void;
  onSamplersValidityChange?: (valid: boolean) => void;
}

/** Mounted only when a dedicated Chapter Novelization model is enabled so disabled renders need no ProvidersProvider. */
const ChapterDedicatedModelFields: React.FC<ChapterDedicatedModelFieldsProps> = ({
  idPrefix,
  value,
  systemOnly,
  disabled,
  maxTokens,
  onChange,
  onSamplersValidityChange,
}) => {
  const store = useProviders();
  const selectedProvider = value.provider_id
    ? store.byId(value.provider_id)
    : undefined;
  const probeResult = value.provider_id
    ? store.status[value.provider_id]?.result
    : undefined;
  const supportedParams = resolveModelSupportedParameters(
    selectedProvider,
    probeResult,
    value.model
  );
  const supportedEfforts = resolveModelReasoningEfforts(
    selectedProvider,
    probeResult,
    value.model
  );

  return (
    <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 10 }}>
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
      <ProseSamplerControl
        value={value.samplers ?? null}
        onChange={(nextSamplers) =>
          onChange({
            ...value,
            samplers: nextSamplers,
          })
        }
        providerType={selectedProvider?.type ?? null}
        model={value.model}
        protocol={probeResult?.protocol ?? null}
        supportedParameters={supportedParams}
        maxTokens={maxTokens}
        roleHint="chapter"
        disabled={disabled}
        onValidityChange={onSamplersValidityChange}
      />
      <ReasoningEffortControl
        value={value.reasoning_effort ?? "auto"}
        onChange={(nextEffort) =>
          onChange({
            ...value,
            reasoning_effort: nextEffort,
          })
        }
        supportedEfforts={supportedEfforts}
        roleHint="chapter"
        maxTokens={maxTokens}
        disabled={disabled}
      />
    </div>
  );
};

export const ChapterModelOverrideControl: React.FC<ChapterModelOverrideControlProps> = ({
  idPrefix,
  value,
  fallbackProfile,
  systemOnly = false,
  disabled = false,
  labelAction,
  maxTokens = null,
  onChange,
  onSamplersValidityChange,
}) => {
  const isEnabled = value != null;
  const onSamplersValidityChangeRef = useRef(onSamplersValidityChange);
  onSamplersValidityChangeRef.current = onSamplersValidityChange;

  useEffect(() => {
    if (!isEnabled) {
      onSamplersValidityChangeRef.current?.(true);
    }
  }, [isEnabled]);

  const handleToggle = (checked: boolean) => {
    if (disabled) return;
    if (!checked) {
      onChange(null);
      return;
    }
    onChange({
      ...fallbackProfile,
      context_size: null,
      samplers: cloneSamplers(fallbackProfile.samplers),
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
        <ChapterDedicatedModelFields
          idPrefix={idPrefix}
          value={value}
          systemOnly={systemOnly}
          disabled={disabled}
          maxTokens={maxTokens}
          onChange={onChange}
          onSamplersValidityChange={onSamplersValidityChange}
        />
      )}

      <div className="form-hint" style={{ fontSize: "0.7rem" }}>
        {isEnabled
          ? "Used for Chapter Novelization whenever no Situational Model Routing rule matches (or when routing is disabled). Active content routing rules still take precedence."
          : `Inherits your Primary Prose (Actor) model. Prose samplers inherit your Primary Actor preset (${getSamplerPresetLabel(fallbackProfile.samplers)}).`}
      </div>
    </div>
  );
};
