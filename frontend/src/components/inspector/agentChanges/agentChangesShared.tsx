import React, { useState } from "react";
import { ArrowRight, ChevronDown, ChevronRight } from "lucide-react";
import type {
  CampaignStateBundle,
  CharacterStateSnapshot,
  Phase4TurnProgress,
  PhysicalStance,
  PhysicalStateResetReason,
  TurnNodeRecord,
  WorldStateSnapshot,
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
  parentWorldSnapshot?: WorldStateSnapshot | null;
  parentCharacterStates?: Record<string, CharacterStateSnapshot> | null;
  isLoadingDetail?: boolean;
  detailError?: string | null;
  onRetryDetail?: () => void;
  isReconciled: boolean;
  progressAgent: Phase4TurnProgress["agents"][string] | undefined;
  turnProgress?: Phase4TurnProgress | null;
  dialogRef: React.RefObject<HTMLDivElement>;
  titleId: string;
  onClose: () => void;
}

export interface AgentModalCardProps {
  icon: React.ReactNode;
  title: React.ReactNode;
  headerMeta?: React.ReactNode;
  defaultOpen?: boolean;
  bodyStyle?: React.CSSProperties;
  children: React.ReactNode;
}

/**
 * Collapsible category card used in Clerk and Character state-change modals.
 * Expanded by default; uses a native toggle button to preserve scroll and accessibility.
 */
export const AgentModalCard: React.FC<AgentModalCardProps> = ({
  icon,
  title,
  headerMeta,
  defaultOpen = true,
  bodyStyle,
  children,
}) => {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  return (
    <div className="agent-modal-card">
      <button
        type="button"
        className="agent-modal-card-header agent-modal-card-toggle"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((prev) => !prev)}
      >
        <span className="agent-modal-card-title-group">
          {icon}
          <span>{title}</span>
        </span>
        <span className="agent-modal-card-header-right">
          {headerMeta}
          {isOpen ? (
            <ChevronDown size={13} aria-hidden="true" />
          ) : (
            <ChevronRight size={13} aria-hidden="true" />
          )}
        </span>
      </button>
      {isOpen && (
        <div className="agent-modal-card-body" style={bodyStyle}>
          {children}
        </div>
      )}
    </div>
  );
};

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
