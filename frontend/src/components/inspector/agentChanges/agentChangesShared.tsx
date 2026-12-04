import React from "react";
import { ArrowRight } from "lucide-react";
import type {
  CampaignStateBundle,
  Phase4TurnProgress,
  PhysicalStance,
  PhysicalStateResetReason,
  TurnNodeRecord,
} from "../../../types";
import {
  formatPhysicalStateResetLabel,
  getPhysicalStanceMeta,
} from "../../../types";

export interface ActiveAgentModalTarget {
  turnId: string;
  agentKey: string; // "clerk" | character_id
}

export interface AgentChangesViewCommonProps {
  target: ActiveAgentModalTarget;
  bundle: CampaignStateBundle;
  turn: TurnNodeRecord | undefined;
  parentTurn: TurnNodeRecord | null | undefined;
  isReconciled: boolean;
  progressAgent: Phase4TurnProgress["agents"][string] | undefined;
  turnProgress?: Phase4TurnProgress | null;
  dialogRef: React.RefObject<HTMLDivElement>;
  titleId: string;
  onClose: () => void;
}

export function renderPhysicalTransitionContent(
  prevStance: PhysicalStance,
  prevContext: string,
  nextStance: PhysicalStance,
  nextContext: string,
  resetReason: PhysicalStateResetReason | null
): React.ReactNode {
  const prevMeta = getPhysicalStanceMeta(prevStance);
  const nextMeta = getPhysicalStanceMeta(nextStance);
  const resetLabel = formatPhysicalStateResetLabel(resetReason);
  const cleanPrevCtx = prevContext.trim();
  const cleanNextCtx = nextContext.trim();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span
          className={`physical-stance-pill physical-stance-pill--${prevMeta.tone}`}
          style={{ opacity: 0.78 }}
        >
          {prevMeta.label}
        </span>
        {cleanPrevCtx && (
          <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
            ({cleanPrevCtx})
          </span>
        )}
        <ArrowRight size={12} color="var(--text-muted)" />
        <span className={`physical-stance-pill physical-stance-pill--${nextMeta.tone}`}>
          {nextMeta.label}
        </span>
        {cleanNextCtx && (
          <span style={{ fontSize: "0.78rem", color: "var(--text-primary)" }}>
            {cleanNextCtx}
          </span>
        )}
        {resetLabel && (
          <span className="badge codex-badge--amber" style={{ fontSize: "0.68rem" }}>
            {resetLabel}
          </span>
        )}
      </div>
    </div>
  );
}
