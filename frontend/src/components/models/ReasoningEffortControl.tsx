import React from "react";
import { Info } from "lucide-react";
import type { ReasoningEffort } from "../../types";
import {
  REASONING_EFFORT_OPTIONS,
  getReasoningTierSupport,
  normalizeReasoningEffort,
  shouldShowLowMaxTokensReasoningHint,
} from "../../utils/reasoningEffort";
import { InfoTooltip } from "../shared/InfoTooltip";

export interface ReasoningEffortControlProps {
  value: ReasoningEffort | undefined | null;
  onChange: (next: ReasoningEffort) => void;
  supportedEfforts?: readonly string[] | null;
  roleHint?: "actor" | "clerk" | "chapter" | "gm";
  maxTokens?: number | null;
  disabled?: boolean;
  label?: string;
  labelAction?: React.ReactNode;
}

const ROLE_TOOLTIP_BY_HINT: Record<NonNullable<ReasoningEffortControlProps["roleHint"]>, string> = {
  actor:
    "Controls internal chain-of-thought effort. Auto stays fast on Prose & Ollama while letting cloud Phase 3 Cognition use provider default; explicit values apply to both Phase 3 & Phase 4.",
  clerk:
    "Controls internal chain-of-thought effort for Clerk calls. Auto suppresses thinking on Phase 1 & Ollama while allowing provider default on cloud Phase 5 Clerk & Wizards.",
  chapter:
    "Controls internal chain-of-thought effort during Chapter Novelization. Auto suppresses thinking for faster prose generation.",
  gm: "Controls internal chain-of-thought effort for Neuromancer / GM Talk. Auto suppresses thinking for snappy responses.",
};

export const ReasoningEffortControl: React.FC<ReasoningEffortControlProps> = ({
  value,
  onChange,
  supportedEfforts,
  roleHint = "actor",
  maxTokens,
  disabled = false,
  label = "Reasoning Effort",
  labelAction,
}) => {
  const current = normalizeReasoningEffort(value);
  const activeOption =
    REASONING_EFFORT_OPTIONS.find((opt) => opt.value === current) ?? REASONING_EFFORT_OPTIONS[0];
  const currentSupport = getReasoningTierSupport(current, supportedEfforts);
  const showLowTokensHint =
    (roleHint === "actor" || roleHint === "chapter") &&
    shouldShowLowMaxTokensReasoningHint(current, maxTokens);

  return (
    <div className="prose-sampler-control reasoning-effort-control">
      <div className="prose-sampler-header">
        <div className="prose-sampler-label-row">
          <span className="form-label">{label}</span>
          <InfoTooltip align="left" text={ROLE_TOOLTIP_BY_HINT[roleHint]} />
        </div>
        {labelAction}
      </div>

      <div
        className="prose-sampler-preset-bar reasoning-effort-bar"
        role="radiogroup"
        aria-label={label}
      >
        {REASONING_EFFORT_OPTIONS.map((opt) => {
          const active = opt.value === current;
          const support = getReasoningTierSupport(opt.value, supportedEfforts);
          const optionDisabled = disabled || (!support.supported && !active);
          const title = !support.supported
            ? `${opt.label} is not listed by this model (clamps to ${support.mappedTo ?? "nearest"})`
            : opt.description;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={active}
              className={`prose-sampler-preset-pill reasoning-effort-pill${active ? " is-active" : ""}`}
              disabled={optionDisabled}
              title={title}
              onClick={() => onChange(opt.value)}
            >
              {opt.shortLabel}
            </button>
          );
        })}
      </div>

      <div className="prose-sampler-desc">
        {activeOption.description}
        {!currentSupport.supported && currentSupport.mappedTo && (
          <span>
            {" "}
            (This model clamps <strong>{activeOption.label}</strong> to{" "}
            <strong>{currentSupport.mappedTo}</strong>.)
          </span>
        )}
      </div>

      {showLowTokensHint && (
        <div className="reasoning-effort-token-hint" role="status">
          <Info size={12} />
          <span>
            Max tokens is {maxTokens}. Explicit reasoning shares this output budget — consider
            1536+ tokens so thinking doesn&apos;t clip prose.
          </span>
        </div>
      )}
    </div>
  );
};
