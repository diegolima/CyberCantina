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

/** Return true if `a` and `b` differ by at most 1 edit (insert, delete, substitute, or transpose). */
export function editDistanceLeOne(a: string, b: string): boolean {
  if (a === b) return true;
  const la = a.length;
  const lb = b.length;
  if (Math.abs(la - lb) > 1) return false;
  if (la === lb) {
    const diffs: number[] = [];
    for (let i = 0; i < la; i++) {
      if (a[i] !== b[i]) {
        diffs.push(i);
        if (diffs.length > 2) return false;
      }
    }
    if (diffs.length === 1) return true;
    if (diffs.length === 2) {
      const [i, j] = diffs;
      return j === i + 1 && a[i] === b[j] && a[j] === b[i];
    }
    return false;
  }
  const shorter = la < lb ? a : b;
  const longer = la < lb ? b : a;
  let i = 0;
  let j = 0;
  let skipped = false;
  while (i < shorter.length && j < longer.length) {
    if (shorter[i] === longer[j]) {
      i++;
      j++;
    } else if (!skipped) {
      skipped = true;
      j++;
    } else {
      return false;
    }
  }
  return true;
}

/**
 * Resolve a relational event or stance target token (character ID, truncated `char_*` ID,
 * or `"user"`/`"player"`) into a human-readable display name using live + turn-snapshotted maps.
 */
export function resolveAgentTargetDisplayName(
  rawTarget: string,
  bundle: CampaignStateBundle,
  turn?: TurnNodeRecord | null
): string {
  const trimmed = (rawTarget || "").trim();
  if (!trimmed) return "";
  const tLow = trimmed.toLowerCase();
  if (tLow === "user" || tLow === "player") {
    return "Player (You)";
  }

  const nameById: Record<string, string> = {};
  for (const [cid, cname] of Object.entries(turn?.cognition_character_names ?? {})) {
    if (cname && cname.trim()) nameById[cid] = cname.trim();
  }
  for (const [cid, cname] of Object.entries(turn?.post_turn?.character_names ?? {})) {
    if (cname && cname.trim()) nameById[cid] = cname.trim();
  }
  for (const [cid, rec] of Object.entries(bundle.character_records ?? {})) {
    if (rec?.name && rec.name.trim()) nameById[cid] = rec.name.trim();
  }
  const personaCharId = bundle.campaign.persona_character_id;
  const personaName = bundle.campaign.persona_snapshot?.name?.trim();
  if (personaCharId && personaName && !nameById[personaCharId]) {
    nameById[personaCharId] = personaName;
  }

  const effPovId =
    turn?.pov_actor_id ||
    bundle.campaign.active_pov_actor_id ||
    personaCharId ||
    null;
  const formatResolved = (id: string, name: string): string =>
    effPovId && personaCharId && id === effPovId && id === personaCharId
      ? `${name} (You)`
      : name;

  if (Object.prototype.hasOwnProperty.call(nameById, trimmed)) {
    return formatResolved(trimmed, nameById[trimmed]);
  }

  const entries = Object.entries(nameById);
  for (const [cid, cname] of entries) {
    if (cid.toLowerCase() === tLow) {
      return formatResolved(cid, cname);
    }
  }

  if (tLow.startsWith("char_") && tLow.length >= 9 && /^[a-z0-9_]+$/.test(tLow)) {
    const charEntries = entries.filter(
      ([cid]) => cid.length >= 9 && cid.toLowerCase().startsWith("char_")
    );
    const prefixMatches = charEntries.filter(([cid]) => {
      const cLow = cid.toLowerCase();
      return cLow.startsWith(tLow) || tLow.startsWith(cLow);
    });
    if (prefixMatches.length === 1) {
      return formatResolved(prefixMatches[0][0], prefixMatches[0][1]);
    }
    if (prefixMatches.length === 0 && tLow.length >= 10) {
      const fuzzyMatches = charEntries.filter(([cid]) =>
        editDistanceLeOne(tLow, cid.toLowerCase())
      );
      if (fuzzyMatches.length === 1) {
        return formatResolved(fuzzyMatches[0][0], fuzzyMatches[0][1]);
      }
    }
  }

  return trimmed;
}
