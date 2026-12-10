import React, { useState } from "react";
import { ChevronDown, ChevronUp, Sparkles } from "lucide-react";
import type { AppliedProseHintRecord } from "../../types";
import { normalizeNarratorHintText } from "../../utils/mentions";

export interface ProseGuidancePillProps {
  guidance: string;
  appliedHints?: AppliedProseHintRecord[];
  defaultExpanded?: boolean;
}

export const ProseGuidancePill: React.FC<ProseGuidancePillProps> = ({
  guidance,
  appliedHints = [],
  defaultExpanded = false,
}) => {
  const [expanded, setExpanded] = useState(Boolean(defaultExpanded));
  const trimmed = guidance.trim();
  if (!trimmed) return null;

  const structuredTexts = new Set(
    appliedHints
      .map((hint) => normalizeNarratorHintText(hint.hint_text).toLowerCase())
      .filter(Boolean)
  );
  const extraLines = trimmed
    .split("\n")
    .map((line) => line.trim())
    .filter(
      (line) =>
        Boolean(line) &&
        !structuredTexts.has(normalizeNarratorHintText(line).toLowerCase())
    );

  const hasAuto = appliedHints.some((hint) => hint.source === "auto");
  const hasManual =
    appliedHints.some((hint) => hint.source === "manual") ||
    extraLines.length > 0;

  let pillLabel = "@narrator guidance";
  let pillVariantClass = "";
  if (hasAuto && hasManual) {
    pillLabel = "@narrator + Auto";
    pillVariantClass = " prose-guidance-pill--mixed";
  } else if (hasAuto) {
    pillLabel = "Auto prose guidance";
    pillVariantClass = " prose-guidance-pill--auto";
  }

  return (
    <div className="prose-guidance-pill-wrap">
      <button
        type="button"
        className={`prose-guidance-pill${pillVariantClass}`}
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        title="Ephemeral prose guidance for this turn only (not kept in future LLM context)"
      >
        <Sparkles size={11} />
        <span>{pillLabel}</span>
        {expanded ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
      </button>
      {expanded && (
        <div className="prose-guidance-body">
          {appliedHints.length > 0 ? (
            <div className="prose-guidance-body-list">
              {appliedHints.map((hint) => (
                <div key={hint.hint_id} className="prose-guidance-body-item">
                  <span
                    className={`prose-guidance-source-tag${
                      hint.source === "auto" ? " is-auto" : ""
                    }`}
                  >
                    {hint.source === "auto" ? "Auto" : "Manual"}
                  </span>
                  <span className="prose-guidance-body-text">
                    {hint.hint_text || hint.label || hint.target_term}
                  </span>
                  {hint.avoided_on_turn === true && (
                    <span className="prose-guidance-outcome is-avoided">
                      ✓ avoided
                    </span>
                  )}
                  {hint.avoided_on_turn === false && (
                    <span className="prose-guidance-outcome is-hit">
                      ↻ still appeared
                    </span>
                  )}
                </div>
              ))}
              {extraLines.map((line, idx) => (
                <div key={`extra_${idx}`} className="prose-guidance-body-item">
                  <span className="prose-guidance-source-tag">Manual</span>
                  <span className="prose-guidance-body-text">{line}</span>
                </div>
              ))}
            </div>
          ) : (
            trimmed
          )}
        </div>
      )}
    </div>
  );
};
