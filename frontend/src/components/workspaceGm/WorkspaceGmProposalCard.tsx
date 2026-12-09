import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, CheckCheck, Copy, Loader2, X } from "lucide-react";
import type { WorkspaceGmProposal } from "../../types";
import {
  clearSelectedChangeIds,
  formatProposalTargetKindLabel,
  getDefaultSelectedChangeIds,
  selectAllChangeIds,
  toggleChangeId,
} from "../../utils/workspaceGmProposalHelpers";
import { WorkspaceGmChangeRow } from "./WorkspaceGmChangeRow";

export interface WorkspaceGmProposalCardProps {
  messageId: string;
  proposal: WorkspaceGmProposal;
  isStreamingPreview?: boolean;
  busyAction?: "apply" | "dismiss";
  errorMessage?: string | null;
  onApply?: (
    messageId: string,
    proposal: WorkspaceGmProposal,
    selectedChangeIds: string[],
    editedValuesMap: Record<string, unknown>
  ) => void;
  onDismiss?: (messageId: string, proposalId: string) => void;
  onClearError?: (proposalId: string) => void;
}

const STATUS_LABELS: Record<WorkspaceGmProposal["status"], string> = {
  pending: "Pending Review",
  applied: "Applied",
  partially_applied: "Partially Applied",
  dismissed: "Dismissed",
};

export const WorkspaceGmProposalCard: React.FC<WorkspaceGmProposalCardProps> = ({
  messageId,
  proposal,
  isStreamingPreview = false,
  busyAction,
  errorMessage,
  onApply,
  onDismiss,
  onClearError,
}) => {
  const [selectedIds, setSelectedIds] = useState<string[]>(() =>
    getDefaultSelectedChangeIds(proposal)
  );
  const [editedMap, setEditedMap] = useState<Record<string, unknown>>({});
  const proposalRef = useRef(proposal);
  proposalRef.current = proposal;

  useEffect(() => {
    setSelectedIds(getDefaultSelectedChangeIds(proposalRef.current));
    setEditedMap({});
  }, [proposal.proposal_id, proposal.status]);

  const isPending = proposal.status === "pending";
  const isBusy = Boolean(busyAction) || isStreamingPreview;
  const kindLabel = formatProposalTargetKindLabel(proposal.target_kind);

  const handleToggle = (changeId: string) => {
    onClearError?.(proposal.proposal_id);
    setSelectedIds((prev) => toggleChangeId(prev, changeId));
  };

  const handleEdit = (changeId: string, nextValue: unknown) => {
    onClearError?.(proposal.proposal_id);
    setEditedMap((prev) => ({ ...prev, [changeId]: nextValue }));
  };

  return (
    <section
      className={`wgm-proposal-card wgm-proposal-card--${proposal.status}`}
      aria-label={`Change proposal for ${proposal.target_label}`}
    >
      <header className="wgm-proposal-header">
        <div className="wgm-proposal-title-row">
          <span className="wgm-proposal-kind-pill">{kindLabel}</span>
          <strong className="wgm-proposal-target">{proposal.target_label}</strong>
          <span className="wgm-proposal-op-pill">
            {proposal.operation === "create" ? "New" : "Edit"}
          </span>
        </div>
        <span className={`wgm-proposal-status-pill wgm-proposal-status-pill--${proposal.status}`}>
          {STATUS_LABELS[proposal.status]}
        </span>
      </header>

      <p className="wgm-proposal-summary">{proposal.summary}</p>

      {isPending &&
        proposal.operation !== "create" &&
        Boolean(proposal.target_id) &&
        proposal.will_fork_cow && (
        <div className="wgm-proposal-cow-banner" role="note">
          <Copy size={13} />
          <span>
            This {kindLabel.toLowerCase()} is active in {proposal.campaigns_using}{" "}
            campaign{proposal.campaigns_using === 1 ? "" : "s"}. Applying edits creates a
            safe Copy-on-Write copy without altering existing runs.
          </span>
        </div>
      )}

      {!isPending &&
        proposal.operation !== "create" &&
        Boolean(proposal.target_id) &&
        Boolean(proposal.applied_target_id) &&
        proposal.applied_target_id !== proposal.target_id && (
        <div className="wgm-proposal-cow-banner" role="note">
          <Copy size={13} />
          <span>Saved to new CoW copy ({proposal.applied_target_id}).</span>
        </div>
      )}

      {isPending && proposal.changes.length > 1 && (
        <div className="wgm-proposal-toolbar">
          <span className="wgm-proposal-count">
            {selectedIds.length} of {proposal.changes.length} selected
          </span>
          <div className="wgm-proposal-toolbar-actions">
            <button
              type="button"
              className="wgm-prop-text-btn"
              disabled={isBusy || selectedIds.length === proposal.changes.length}
              onClick={() => setSelectedIds(selectAllChangeIds(proposal))}
            >
              Select all
            </button>
            <button
              type="button"
              className="wgm-prop-text-btn"
              disabled={isBusy || selectedIds.length === 0}
              onClick={() => setSelectedIds(clearSelectedChangeIds())}
            >
              Clear
            </button>
          </div>
        </div>
      )}

      <div className="wgm-proposal-list">
        {proposal.changes.map((chg) => (
          <WorkspaceGmChangeRow
            key={chg.change_id}
            change={chg}
            isPendingCard={isPending}
            isSelected={selectedIds.includes(chg.change_id)}
            isBusy={isBusy}
            editedMap={editedMap}
            onToggleSelected={handleToggle}
            onUpdateEditedValue={handleEdit}
          />
        ))}
      </div>

      {errorMessage && (
        <div className="wgm-proposal-error" role="alert">
          <AlertTriangle size={13} />
          <span>{errorMessage}</span>
        </div>
      )}

      {isPending && (
        <footer className="wgm-proposal-footer">
          <button
            type="button"
            className="btn wgm-proposal-dismiss-btn"
            disabled={isBusy}
            onClick={() => onDismiss?.(messageId, proposal.proposal_id)}
          >
            {busyAction === "dismiss" ? (
              <Loader2 size={12} className="spinning" />
            ) : (
              <X size={12} />
            )}
            <span>Dismiss</span>
          </button>

          <button
            type="button"
            className="btn btn-primary wgm-proposal-apply-btn"
            disabled={isBusy || selectedIds.length === 0}
            onClick={() => onApply?.(messageId, proposal, selectedIds, editedMap)}
          >
            {busyAction === "apply" ? (
              <Loader2 size={12} className="spinning" />
            ) : selectedIds.length > 1 ? (
              <CheckCheck size={12} />
            ) : (
              <Check size={12} />
            )}
            <span>
              {isStreamingPreview
                ? "Finalizing…"
                : `Apply Selected (${selectedIds.length})`}
            </span>
          </button>
        </footer>
      )}
    </section>
  );
};
