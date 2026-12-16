import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCheck,
  ChevronDown,
  Copy,
  Loader2,
  X,
} from "lucide-react";
import type { WorkspaceGmProposal } from "../../types";
import {
  clearSelectedChangeIds,
  formatProposalTargetKindLabel,
  getDefaultSelectedChangeIds,
  getLockedRequiredChangeIds,
  isRequiredCreateChangeItem,
  selectAllChangeIds,
  toggleChangeId,
} from "../../utils/workspaceGmProposalHelpers";
import { WorkspaceGmChangeRow } from "./WorkspaceGmChangeRow";

export interface WorkspaceGmProposalCardProps {
  messageId: string;
  proposal: WorkspaceGmProposal;
  isStreamingPreview?: boolean;
  defaultExpanded?: boolean;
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

export function shouldWorkspaceProposalBeExpanded(
  status: WorkspaceGmProposal["status"],
  defaultExpanded?: boolean
): boolean {
  return defaultExpanded ?? status === "pending";
}

function getProposalStatusLabel(proposal: WorkspaceGmProposal): string {
  const appliedCount = proposal.changes.filter(
    (c) => c.item_status === "applied"
  ).length;
  const totalCount = proposal.changes.length;
  switch (proposal.status) {
    case "pending":
      return "Pending Review";
    case "applied":
      return totalCount > 1 ? `Applied (${appliedCount}/${totalCount})` : "Applied";
    case "partially_applied":
      return `Partially Applied (${appliedCount}/${totalCount})`;
    case "dismissed":
      return "Dismissed";
  }
}

export const WorkspaceGmProposalCard: React.FC<WorkspaceGmProposalCardProps> = ({
  messageId,
  proposal,
  isStreamingPreview = false,
  defaultExpanded,
  busyAction,
  errorMessage,
  onApply,
  onDismiss,
  onClearError,
}) => {
  const isPending = proposal.status === "pending";
  const [selectedIds, setSelectedIds] = useState<string[]>(() =>
    getDefaultSelectedChangeIds(proposal)
  );
  const [editedMap, setEditedMap] = useState<Record<string, unknown>>({});
  const [isExpanded, setIsExpanded] = useState<boolean>(() =>
    shouldWorkspaceProposalBeExpanded(proposal.status, defaultExpanded)
  );
  const proposalRef = useRef(proposal);
  proposalRef.current = proposal;
  const defaultExpandedRef = useRef(defaultExpanded);
  defaultExpandedRef.current = defaultExpanded;

  useEffect(() => {
    setSelectedIds(getDefaultSelectedChangeIds(proposalRef.current));
    setEditedMap({});
  }, [proposal.proposal_id, proposal.status]);

  useEffect(() => {
    setIsExpanded(
      shouldWorkspaceProposalBeExpanded(
        proposalRef.current.status,
        defaultExpandedRef.current
      )
    );
  }, [proposal.proposal_id, proposal.status]);

  const showBody = isPending || isExpanded;
  const isBusy = Boolean(busyAction) || isStreamingPreview;
  const kindLabel =
    proposal.target_kind === "character" && proposal.target_scope === "world_bundled"
      ? `World Cast${proposal.target_world_name ? ` · ${proposal.target_world_name}` : ""}`
      : formatProposalTargetKindLabel(proposal.target_kind);
  const statusLabel = getProposalStatusLabel(proposal);
  const hasCowCopy =
    !isPending &&
    proposal.operation !== "create" &&
    Boolean(proposal.target_id) &&
    Boolean(proposal.applied_target_id) &&
    proposal.applied_target_id !== proposal.target_id;

  const handleToggle = (changeId: string) => {
    onClearError?.(proposal.proposal_id);
    setSelectedIds((prev) => toggleChangeId(prev, changeId, proposal));
  };
  const lockedIds = getLockedRequiredChangeIds(proposal);

  const handleEdit = (changeId: string, nextValue: unknown) => {
    onClearError?.(proposal.proposal_id);
    setEditedMap((prev) => ({ ...prev, [changeId]: nextValue }));
  };

  const titleRowContent = (
    <div className="wgm-proposal-title-row">
      <span className="wgm-proposal-kind-pill">{kindLabel}</span>
      <strong className="wgm-proposal-target">{proposal.target_label}</strong>
      <span className="wgm-proposal-op-pill">
        {proposal.operation === "create" ? "New" : "Edit"}
      </span>
      {!showBody && hasCowCopy && (
        <span
          className="wgm-proposal-cow-pill"
          title={`Saved to new CoW copy (${proposal.applied_target_id})`}
        >
          <Copy size={10} />
          <span>CoW copy</span>
        </span>
      )}
    </div>
  );

  const statusPill = (
    <span className={`wgm-proposal-status-pill wgm-proposal-status-pill--${proposal.status}`}>
      {statusLabel}
    </span>
  );

  return (
    <section
      className={`wgm-proposal-card wgm-proposal-card--${proposal.status}${
        !showBody ? " wgm-proposal-card--collapsed" : ""
      }`}
      aria-label={`Change proposal for ${proposal.target_label}`}
    >
      <header className="wgm-proposal-header">
        {isPending ? (
          <>
            {titleRowContent}
            {statusPill}
          </>
        ) : (
          <button
            type="button"
            className="wgm-proposal-header-toggle"
            aria-expanded={isExpanded}
            aria-label={
              isExpanded
                ? `Collapse proposal for ${proposal.target_label}`
                : `Expand proposal for ${proposal.target_label}`
            }
            onClick={() => setIsExpanded((v) => !v)}
          >
            {titleRowContent}
            <span className="wgm-proposal-header-right">
              {statusPill}
              <ChevronDown
                size={13}
                className={`wgm-proposal-chevron${
                  isExpanded ? " wgm-proposal-chevron--open" : ""
                }`}
                aria-hidden="true"
              />
            </span>
          </button>
        )}
      </header>

      {showBody && (
        <>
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

          {hasCowCopy && (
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
                  disabled={isBusy || selectedIds.length <= lockedIds.length}
                  onClick={() => setSelectedIds(clearSelectedChangeIds(proposal))}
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
                isRequiredLocked={isRequiredCreateChangeItem(proposal, chg)}
                isBusy={isBusy}
                editedMap={editedMap}
                onToggleSelected={handleToggle}
                onUpdateEditedValue={handleEdit}
              />
            ))}
          </div>
        </>
      )}

      {errorMessage && (
        <div className="wgm-proposal-error" role="alert">
          <AlertTriangle size={13} />
          <span>{errorMessage}</span>
        </div>
      )}

      {showBody && isPending && (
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
