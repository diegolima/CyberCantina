import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import type {
  ProseSamplerConfig,
  ProviderType,
  SamplerPresetId,
} from "../../types";
import {
  SAMPLER_FIELD_SPECS,
  SAMPLER_PRESETS,
  SAMPLER_PRESET_META,
  SAMPLER_PRESET_ORDER,
  type SamplerFieldKey,
  UNWINDOWED_LONG_FORM_MAX_TOKENS,
  canonicalizeSamplers,
  formatSamplersSummary,
  getSamplerCapabilities,
  getUnsupportedActiveSamplers,
  getUnwindowedBypassedSamplers,
  resolveSamplerValues,
} from "../../utils/samplerPresets";
import { InfoTooltip } from "../shared/InfoTooltip";
import { DisclosureSection } from "./DisclosureSection";
import { NullableSamplerSlider } from "./NullableSamplerSlider";

function formatBypassSliderReason(
  reason: "unwindowed_preset" | "unwindowed_long_form" | null,
  providerLabel: string,
  isChapterUnderThreshold: boolean
): string | null {
  if (!reason) return null;
  if (reason === "unwindowed_long_form") {
    if (isChapterUnderThreshold) {
      return "Auto-bypassed for Chapter Novelization when no sliding repeat_last_n window is present.";
    }
    return `Auto-bypassed for long-form output (> ${UNWINDOWED_LONG_FORM_MAX_TOKENS.toLocaleString("en-US")} tokens) when no sliding repeat_last_n window is present.`;
  }
  return `Auto-bypassed on ${providerLabel} because the preset omits unwindowed cumulative penalties without repeat_last_n.`;
}

export interface ProseSamplerControlProps {
  value: ProseSamplerConfig | null | undefined;
  onChange: (next: ProseSamplerConfig | null) => void;
  providerType?: ProviderType | null;
  model?: string;
  protocol?: "ollama_native" | "openai_compat" | null;
  supportedParameters?: readonly string[] | null;
  maxTokens?: number | null;
  roleHint?: "actor" | "chapter";
  disabled?: boolean;
  onValidityChange?: (valid: boolean) => void;
}

/** Progressive-disclosure Actor prose sampler control: upfront Preset picker + collapsed Advanced Samplers. */
export const ProseSamplerControl: React.FC<ProseSamplerControlProps> = ({
  value,
  onChange,
  providerType = "ollama",
  model = "",
  protocol = null,
  supportedParameters = null,
  maxTokens = null,
  roleHint = "actor",
  disabled = false,
  onValidityChange,
}) => {
  const canonical = useMemo(() => canonicalizeSamplers(value), [value]);
  const activePreset: SamplerPresetId = canonical?.preset ?? "default";
  const resolvedValues = useMemo(() => resolveSamplerValues(canonical), [canonical]);

  const capabilities = useMemo(
    () =>
      getSamplerCapabilities({
        providerType,
        model,
        protocol,
        supportedParameters,
      }),
    [providerType, model, protocol, supportedParameters]
  );

  const unsupportedActive = useMemo(
    () => getUnsupportedActiveSamplers(canonical, capabilities),
    [canonical, capabilities]
  );

  const bypassedInfo = useMemo(
    () =>
      getUnwindowedBypassedSamplers(canonical, {
        providerType,
        model,
        protocol,
        supportedParameters,
        maxTokens,
        roleHint,
      }),
    [canonical, providerType, model, protocol, supportedParameters, maxTokens, roleHint]
  );

  const bypassedKeys = useMemo(
    () => new Set(bypassedInfo.specs.map((s) => s.key)),
    [bypassedInfo]
  );

  const [invalidFields, setInvalidFields] = useState<Partial<Record<SamplerFieldKey, boolean>>>({});
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const handleFieldValidity = useCallback((key: SamplerFieldKey, valid: boolean) => {
    setInvalidFields((prev) => {
      const wasInvalid = Boolean(prev[key]);
      if (wasInvalid === !valid) return prev;
      const next = { ...prev };
      if (valid) {
        delete next[key];
      } else {
        next[key] = true;
      }
      return next;
    });
  }, []);

  const invalidCount = Object.keys(invalidFields).length;
  const onValidityChangeRef = useRef(onValidityChange);
  onValidityChangeRef.current = onValidityChange;

  useEffect(() => {
    onValidityChangeRef.current?.(invalidCount === 0);
  }, [invalidCount]);

  const handleSelectPreset = (presetId: SamplerPresetId) => {
    if (disabled) return;
    if (presetId === "default") {
      onChange(null);
      return;
    }
    if (presetId === "custom") {
      setAdvancedOpen(true);
      if (activePreset === "custom" || activePreset === "default") return;
      const seeded = resolveSamplerValues(canonical);
      onChange({ preset: "custom", ...seeded });
      return;
    }
    onChange({ preset: presetId, ...SAMPLER_PRESETS[presetId] });
  };

  const handleFieldCommit = (key: SamplerFieldKey, nextVal: number | null) => {
    if (disabled) return;
    const base: ProseSamplerConfig =
      activePreset === "custom" && canonical
        ? { ...canonical, preset: "custom" }
        : { preset: "custom", ...resolvedValues };
    if (nextVal === null) {
      delete base[key];
    } else {
      base[key] = nextVal;
    }
    onChange(canonicalizeSamplers(base));
  };

  const coreSpecs = useMemo(
    () => SAMPLER_FIELD_SPECS.filter((s) => s.group === "core"),
    []
  );
  const extendedSpecs = useMemo(
    () => SAMPLER_FIELD_SPECS.filter((s) => s.group === "extended"),
    []
  );

  const renderSlider = (spec: (typeof SAMPLER_FIELD_SPECS)[number]) => {
    let unsupportedReason: string | null = null;
    if (!capabilities.supported.has(spec.key)) {
      if (spec.key === "top_p" && capabilities.claudeTopPBlocked) {
        unsupportedReason = "Claude rejects Top-P alongside Temperature.";
      } else {
        unsupportedReason = `${spec.label} is not supported by ${capabilities.providerLabel}.`;
      }
    }
    const bypassedReason = formatBypassSliderReason(
      bypassedKeys.has(spec.key) ? bypassedInfo.reason : null,
      bypassedInfo.providerLabel,
      roleHint === "chapter" &&
        (maxTokens == null || maxTokens <= UNWINDOWED_LONG_FORM_MAX_TOKENS)
    );
    const displayVal =
      activePreset === "custom"
        ? (canonical?.[spec.key] ?? null)
        : (resolvedValues[spec.key] ?? null);

    return (
      <NullableSamplerSlider
        key={spec.key}
        spec={spec}
        value={displayVal}
        disabled={disabled}
        unsupportedReason={unsupportedReason}
        bypassedReason={bypassedReason}
        onCommit={(nextVal) => handleFieldCommit(spec.key, nextVal)}
        onValidityChange={(valid) => handleFieldValidity(spec.key, valid)}
      />
    );
  };

  const capabilityNotice = useMemo(() => {
    if (unsupportedActive.length === 0) return null;
    const names = unsupportedActive.map((s) => s.shortLabel).join(", ");
    const suffix =
      bypassedInfo.specs.length > 0 ? "" : " (supported penalties still apply)";
    const claudeSuffix =
      bypassedInfo.specs.length > 0 ? "" : "; supported penalties still apply";
    if (
      capabilities.claudeTopPBlocked &&
      unsupportedActive.some((s) => s.key === "top_p")
    ) {
      return `Claude omits Top-P when Temperature is set (${names} skipped${claudeSuffix}).`;
    }
    return `Skipped on ${capabilities.providerLabel}: ${names}${suffix}.`;
  }, [unsupportedActive, capabilities, bypassedInfo.specs.length]);

  const bypassNotice = useMemo(() => {
    if (bypassedInfo.specs.length === 0 || !bypassedInfo.reason) return null;
    const names = bypassedInfo.specs.map((s) => s.shortLabel).join(", ");
    if (bypassedInfo.reason === "unwindowed_long_form") {
      if (
        roleHint === "chapter" &&
        (maxTokens == null || maxTokens <= UNWINDOWED_LONG_FORM_MAX_TOKENS)
      ) {
        return `Auto-bypassed for Chapter Novelization (no sliding window): ${names} (Min-P, Top-P, and Presence Pen still apply).`;
      }
      return `Auto-bypassed for long-form output (> ${UNWINDOWED_LONG_FORM_MAX_TOKENS.toLocaleString("en-US")} tokens, no sliding window): ${names} (Min-P, Top-P, and Presence Pen still apply).`;
    }
    return `Auto-bypassed on ${bypassedInfo.providerLabel} (no sliding window): ${names} (Min-P, Top-P, and Presence Pen still apply).`;
  }, [bypassedInfo, roleHint, maxTokens]);

  return (
    <div className="prose-sampler-control">
      <div className="prose-sampler-header">
        <div className="prose-sampler-label-row">
          <span className="form-label">Anti-Repetition Preset</span>
          <InfoTooltip
            align="left"
            text="Applies engine-native decoding & anti-repetition parameters strictly to Phase 4 Actor prose and Chapter Novelization (never Clerk or JSON extraction)."
          />
        </div>
        {activePreset !== "default" && !disabled && (
          <button
            type="button"
            className="prose-sampler-reset-btn"
            onClick={() => onChange(null)}
          >
            <RotateCcw size={11} />
            Reset to Default
          </button>
        )}
      </div>

      <div
        className="prose-sampler-preset-bar"
        role="radiogroup"
        aria-label="Anti-Repetition Preset"
      >
        {SAMPLER_PRESET_ORDER.map((presetId) => {
          const meta = SAMPLER_PRESET_META[presetId];
          const active = activePreset === presetId;
          return (
            <button
              key={presetId}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled}
              className={`prose-sampler-preset-pill${active ? " is-active" : ""}`}
              onClick={() => handleSelectPreset(presetId)}
            >
              {meta.label}
            </button>
          );
        })}
      </div>

      <div className="prose-sampler-desc">
        {SAMPLER_PRESET_META[activePreset].description}
      </div>

      {capabilityNotice && (
        <div className="prose-sampler-capability-note" role="status">
          <AlertTriangle size={12} />
          <span>{capabilityNotice}</span>
        </div>
      )}

      {bypassNotice && (
        <div className="prose-sampler-capability-note" role="status">
          <AlertTriangle size={12} />
          <span>{bypassNotice}</span>
        </div>
      )}

      <DisclosureSection
        title="Advanced Samplers"
        summary={formatSamplersSummary(canonical)}
        invalidCount={invalidCount}
        open={advancedOpen}
        onOpenChange={setAdvancedOpen}
      >
        <div className="prose-sampler-groups">
          <div className="prose-sampler-group">
            <div className="prose-sampler-group-title">
              Core Sampling &amp; Repetition
            </div>
            {coreSpecs.map(renderSlider)}
          </div>
          <div className="prose-sampler-group">
            <div className="prose-sampler-group-title">
              Extended Anti-Slop (DRY &amp; XTC)
            </div>
            {extendedSpecs.map(renderSlider)}
          </div>
        </div>
      </DisclosureSection>
    </div>
  );
};
