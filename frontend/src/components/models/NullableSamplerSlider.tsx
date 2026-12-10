import React, { useEffect, useId, useRef, useState } from "react";
import { X } from "lucide-react";
import type { SamplerFieldSpec } from "../../utils/samplerPresets";
import { InfoTooltip } from "../shared/InfoTooltip";

export interface NullableSamplerSliderProps {
  spec: SamplerFieldSpec;
  value: number | null | undefined;
  disabled?: boolean;
  unsupportedReason?: string | null;
  bypassedReason?: string | null;
  onCommit: (next: number | null) => void;
  onValidityChange?: (valid: boolean) => void;
}

function roundSamplerValue(val: number, spec: SamplerFieldSpec): number {
  if (spec.integer) return Math.round(val);
  const factor = 10 ** spec.decimals;
  return Math.round((val + Number.EPSILON) * factor) / factor;
}

function formatSamplerValue(val: number, spec: SamplerFieldSpec): string {
  return spec.integer ? String(Math.round(val)) : String(roundSamplerValue(val, spec));
}

function parseSamplerDraft(raw: string, spec: SamplerFieldSpec): number | null {
  const trimmed = raw.trim().replace(",", ".");
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  if (spec.integer && !Number.isInteger(num)) return null;
  const rounded = roundSamplerValue(num, spec);
  if (rounded < spec.min || rounded > spec.max) return null;
  return rounded;
}

/** Nullable numeric slider + input ("Auto" when null) with provider-capability muting. */
export const NullableSamplerSlider: React.FC<NullableSamplerSliderProps> = ({
  spec,
  value,
  disabled = false,
  unsupportedReason = null,
  bypassedReason = null,
  onCommit,
  onValidityChange,
}) => {
  const inputId = useId();
  const isSet = typeof value === "number" && Number.isFinite(value);
  const [draft, setDraft] = useState(isSet ? formatSamplerValue(value, spec) : "");
  const [focused, setFocused] = useState(false);

  const trimmed = draft.trim();
  const parsed = parseSamplerDraft(draft, spec);
  const isValid = Boolean(unsupportedReason) || trimmed === "" || parsed !== null;

  const onValidityChangeRef = useRef(onValidityChange);
  onValidityChangeRef.current = onValidityChange;

  useEffect(() => {
    if (!focused) {
      setDraft(isSet ? formatSamplerValue(value, spec) : "");
    }
  }, [isSet, value, focused, spec]);

  useEffect(() => {
    onValidityChangeRef.current?.(isValid);
  }, [isValid]);

  const effectiveDisabled = disabled || Boolean(unsupportedReason);
  const rangeValue = isSet ? value : spec.defaultAnchor;

  const handleTextChange = (nextText: string) => {
    setDraft(nextText);
    const t = nextText.trim();
    if (t === "") {
      if (isSet) onCommit(null);
      return;
    }
    const nextNum = parseSamplerDraft(nextText, spec);
    if (nextNum !== null && nextNum !== value) {
      onCommit(nextNum);
    }
  };

  const handleBlur = () => {
    setFocused(false);
    const t = draft.trim();
    if (t === "") {
      setDraft("");
      if (isSet) onCommit(null);
      return;
    }
    const nextNum = parseSamplerDraft(draft, spec);
    if (nextNum === null) {
      setDraft(isSet ? formatSamplerValue(value, spec) : "");
    } else {
      setDraft(formatSamplerValue(nextNum, spec));
      if (nextNum !== value) onCommit(nextNum);
    }
  };

  return (
    <div
      className={`prose-sampler-slider${unsupportedReason ? " is-unsupported" : ""}`}
    >
      <div className="prose-sampler-slider-head">
        <label className="prose-sampler-slider-label" htmlFor={inputId}>
          <span>{spec.label}</span>
          <InfoTooltip align="left" text={spec.hint} />
        </label>
        {unsupportedReason ? (
          <span
            className="prose-sampler-unsupported-pill"
            title={unsupportedReason}
          >
            Unsupported
          </span>
        ) : bypassedReason ? (
          <span
            className="prose-sampler-bypassed-pill"
            title={bypassedReason}
          >
            Bypassed
          </span>
        ) : !isSet ? (
          <span className="prose-sampler-auto-pill">Auto</span>
        ) : null}
      </div>

      <div className="prose-sampler-slider-row">
        <input
          type="range"
          className="nsf-range"
          min={spec.min}
          max={spec.max}
          step={spec.step}
          value={rangeValue}
          disabled={effectiveDisabled}
          aria-label={spec.label}
          onChange={(e) => {
            const next = roundSamplerValue(Number(e.target.value), spec);
            setDraft(formatSamplerValue(next, spec));
            onCommit(next);
          }}
        />
        <input
          id={inputId}
          type="text"
          inputMode={spec.integer ? "numeric" : "decimal"}
          placeholder="Auto"
          className={`prose-sampler-num-input${!isValid ? " is-invalid" : ""}`}
          value={draft}
          disabled={effectiveDisabled}
          aria-label={`${spec.label} numeric value`}
          onFocus={() => setFocused(true)}
          onBlur={handleBlur}
          onChange={(e) => handleTextChange(e.target.value)}
        />
        {isSet && !unsupportedReason && (
          <button
            type="button"
            className="prose-sampler-clear-btn"
            disabled={disabled}
            title={`Reset ${spec.label} to Auto`}
            aria-label={`Reset ${spec.label} to Auto`}
            onClick={() => {
              setDraft("");
              onCommit(null);
            }}
          >
            <X size={12} />
          </button>
        )}
      </div>

      {!isValid && (
        <div className="nsf-error" role="alert">
          Enter {spec.integer ? "an integer" : "a number"} between {spec.min} and {spec.max}, or clear for Auto.
        </div>
      )}
    </div>
  );
};
