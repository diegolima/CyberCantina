import React, { useState } from "react";
import { ChevronDown, ChevronUp, Sparkles } from "lucide-react";

export interface ProseGuidancePillProps {
  guidance: string;
  defaultExpanded?: boolean;
}

export const ProseGuidancePill: React.FC<ProseGuidancePillProps> = ({
  guidance,
  defaultExpanded = false,
}) => {
  const [expanded, setExpanded] = useState(Boolean(defaultExpanded));
  const trimmed = guidance.trim();
  if (!trimmed) return null;

  return (
    <div className="prose-guidance-pill-wrap">
      <button
        type="button"
        className="prose-guidance-pill"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        title="Ephemeral @narrator prose guidance for this turn only (not kept in future LLM context)"
      >
        <Sparkles size={11} />
        <span>@narrator guidance</span>
        {expanded ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
      </button>
      {expanded && <div className="prose-guidance-body">{trimmed}</div>}
    </div>
  );
};
