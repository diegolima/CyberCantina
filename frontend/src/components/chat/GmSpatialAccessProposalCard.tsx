import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  ArrowRight,
  CheckCircle2,
  KeyRound,
  Loader2,
  Lock,
  X,
} from "lucide-react";
import type {
  GmSpatialAccessChangeItem,
  GmSpatialAccessChangeKind,
  GmSpatialAccessProposal,
  GmSpatialAccessProposalDraft,
} from "../../types";
import { GmSpatialAccessResolvedBanner } from "./GmProposalResolvedDetails";

export const SPATIAL_ACCESS_CHANGE_META: Record<
  GmSpatialAccessChangeKind,
  { label: string; tone: "emerald" | "rose" | "amber" }
> = {
  world_unblocked: { label: "World Unlock", tone: "emerald" },
  world_relocked: { label: "World Relock", tone: "rose" },
  world_lock_reset: { label: "Reset Lock", tone: "amber" },
  actor_access_granted: { label: "Grant Clearance", tone: "emerald" },
  actor_access_revoked: { label: "Revoke Clearance", tone: "rose" },
  bind_item_key: { label: "Bind Item Key", tone: "amber" },
  unbind_item_key: { label: "Unbind Item Key", tone: "rose" },
};

export interface GmSpatialAccessProposalCardProps {
  proposal: GmSpatialAccessProposal;
  unlockLore: boolean;
  defaultExpanded?: boolean;
  isBusy?: boolean;
  error?: string | null;
  onConfirm?: (draft: GmSpatialAccessProposalDraft) => void;
  onCancel?: () => void;
}

export const GmSpatialAccessProposalCard: React.FC<
  GmSpatialAccessProposalCardProps
> = ({
  proposal,
  unlockLore,
  defaultExpanded = false,
  isBusy = false,
  error = null,
  onConfirm,
  onCancel,
}) => {
  const [changes, setChanges] = useState<GmSpatialAccessChangeItem[]>(
    () => proposal.draft.changes ?? []
  );
  const [resolvedExpanded, setResolvedExpanded] = useState(defaultExpanded);

  useEffect(() => {
    setChanges(proposal.draft.changes ?? []);
  }, [proposal.id, proposal.draft.changes]);

  if (proposal.status !== "pending") {
    return (
      <GmSpatialAccessResolvedBanner
        proposal={proposal}
        unlockLore={unlockLore}
        isExpanded={resolvedExpanded}
        onToggleExpanded={() => setResolvedExpanded((v) => !v)}
      />
    );
  }

  const isSecretMasked = Boolean(proposal.masked_secret);
  const isLocked = !unlockLore || isSecretMasked;
  const includedCount = changes.filter((c) => c.include).length;
  const canConfirm = !isLocked && !isBusy && includedCount > 0;

  const toggleInclude = (idx: number) => {
    setChanges((prev) =>
      prev.map((item, i) =>
        i === idx ? { ...item, include: !item.include } : item
      )
    );
  };

  const toggleBidirectional = (idx: number) => {
    setChanges((prev) =>
      prev.map((item, i) =>
        i === idx ? { ...item, bidirectional: !item.bidirectional } : item
      )
    );
  };

  return (
    <div className="gm-codex-proposal-card gm-spatial-access-proposal-card">
      <div className="gm-codex-proposal-head">
        <div className="gm-codex-proposal-title-row">
          <KeyRound size={14} color="var(--accent-amber)" />
          <span>Spatial Access Proposal</span>
          {(proposal.draft.source_turns?.length ?? 0) > 0 && (
            <span className="gm-spatial-access-turns">
              {proposal.draft.source_turns.map((turnNum) => (
                <span key={turnNum} className="gm-codex-source-turn-pill">
                  Turn #{turnNum}
                </span>
              ))}
            </span>
          )}
        </div>
        {isLocked && (
          <span className="gm-codex-mode-badge gm-codex-mode-badge--locked">
            <Lock size={11} />
            <span>{isSecretMasked ? "Secret Masked" : "GM Mode Required"}</span>
          </span>
        )}
      </div>

      <div className="gm-spatial-access-summary">
        <strong>{proposal.draft.summary}</strong>
        {proposal.draft.rationale && !isSecretMasked && (
          <p className="gm-spatial-access-rationale">{proposal.draft.rationale}</p>
        )}
      </div>

      {isLocked && (
        <div className="gm-codex-lock-banner">
          <AlertTriangle size={13} color="var(--accent-amber)" />
          <span>
            {isSecretMasked
              ? "Hidden link or secret details are masked. Enable GM Mode and reveal or inspect the secret links before applying these access changes."
              : "Switch on GM Mode (Unlock Lore) in Campaign Settings to confirm map lock, clearance, or item key changes."}
          </span>
        </div>
      )}

      {!isSecretMasked && changes.length > 0 && (
        <ul className="gm-spatial-access-change-list">
          {changes.map((chg, idx) => {
            const meta = SPATIAL_ACCESS_CHANGE_META[chg.kind] ?? {
              label: chg.kind,
              tone: "amber" as const,
            };
            return (
              <li
                key={chg.id}
                className={`gm-spatial-access-change-row${
                  chg.include ? "" : " is-excluded"
                }`}
              >
                <label className="gm-spatial-access-change-check">
                  <input
                    type="checkbox"
                    checked={Boolean(chg.include)}
                    disabled={isBusy || isLocked}
                    onChange={() => toggleInclude(idx)}
                  />
                  <span
                    className={`gm-spatial-access-kind-badge is-${meta.tone}`}
                  >
                    {meta.label}
                  </span>
                </label>
                <div className="gm-spatial-access-change-body">
                  <span className="gm-spatial-access-route">
                    <span>{chg.from_location_name || chg.from_location_id}</span>
                    {chg.bidirectional ? (
                      <ArrowLeftRight size={12} aria-label="bidirectional" />
                    ) : (
                      <ArrowRight size={12} aria-label="one-way" />
                    )}
                    <span>{chg.to_location_name || chg.to_location_id}</span>
                  </span>
                  {(chg.actor_name || chg.actor_id || chg.item_name || chg.item_id) && (
                    <span className="gm-spatial-access-meta-tags">
                      {(chg.actor_name || chg.actor_id) && (
                        <span className="gm-spatial-access-tag">
                          Actor: {chg.actor_name || chg.actor_id}
                        </span>
                      )}
                      {(chg.item_name || chg.item_id) && (
                        <span className="gm-spatial-access-tag is-item">
                          Item: {chg.item_name || chg.item_id}
                        </span>
                      )}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  className={`btn btn-xs gm-spatial-access-dir-btn${
                    chg.bidirectional ? " is-bidirectional" : ""
                  }`}
                  disabled={isBusy || isLocked}
                  title={
                    chg.bidirectional
                      ? "Applies to both directions; click for one-way"
                      : "Applies one-way; click for bidirectional"
                  }
                  onClick={() => toggleBidirectional(idx)}
                >
                  {chg.bidirectional ? "Both Ways" : "One-Way"}
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {error && (
        <div className="gm-codex-proposal-error" role="alert">
          {error}
        </div>
      )}

      <div className="gm-codex-proposal-footer">
        <button
          type="button"
          className="btn btn-sm"
          disabled={isBusy}
          onClick={() => onCancel?.()}
        >
          <X size={12} />
          <span>Dismiss</span>
        </button>
        <button
          type="button"
          className="btn btn-sm btn-emerald"
          disabled={!canConfirm}
          onClick={() => onConfirm?.({ ...proposal.draft, changes })}
        >
          {isBusy ? (
            <Loader2 size={12} className="spinning" />
          ) : (
            <CheckCircle2 size={12} />
          )}
          <span>
            Confirm Access ({includedCount}/{changes.length})
          </span>
        </button>
      </div>
    </div>
  );
};
