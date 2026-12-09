import { useCallback, useState } from "react";
import { workspaceGmApi } from "../api/workspaceGm";
import type {
  WorkspaceGmProposal,
  WorkspaceGmProposalApplyResponse,
} from "../types";
import {
  buildEditedValuesPayload,
  checkOpenModalDirtyConflict,
  type OpenModalDirtyState,
} from "../utils/workspaceGmProposalHelpers";

export interface UseWorkspaceGmProposalsOptions {
  openModalState: OpenModalDirtyState;
  replaceMessageProposal: (
    messageId: string,
    updatedProposal: WorkspaceGmProposal
  ) => void;
  onProposalApplied: (resp: WorkspaceGmProposalApplyResponse) => Promise<void> | void;
}

export interface UseWorkspaceGmProposalsReturn {
  busyProposalIds: Record<string, "apply" | "dismiss">;
  proposalErrors: Record<string, string>;
  clearProposalError: (proposalId: string) => void;
  applyProposal: (
    messageId: string,
    proposal: WorkspaceGmProposal,
    selectedChangeIds: string[],
    editedValuesMap: Record<string, unknown>
  ) => Promise<void>;
  dismissProposal: (messageId: string, proposalId: string) => Promise<void>;
}

export function useWorkspaceGmProposals({
  openModalState,
  replaceMessageProposal,
  onProposalApplied,
}: UseWorkspaceGmProposalsOptions): UseWorkspaceGmProposalsReturn {
  const [busyProposalIds, setBusyProposalIds] = useState<
    Record<string, "apply" | "dismiss">
  >({});
  const [proposalErrors, setProposalErrors] = useState<Record<string, string>>(
    {}
  );

  const clearProposalError = useCallback((proposalId: string) => {
    setProposalErrors((prev) => {
      if (!(proposalId in prev)) return prev;
      const next = { ...prev };
      delete next[proposalId];
      return next;
    });
  }, []);

  const applyProposal = useCallback(
    async (
      messageId: string,
      proposal: WorkspaceGmProposal,
      selectedChangeIds: string[],
      editedValuesMap: Record<string, unknown>
    ) => {
      const pid = proposal.proposal_id;
      if (busyProposalIds[pid] || proposal.status !== "pending") return;
      if (selectedChangeIds.length === 0) {
        setProposalErrors((prev) => ({
          ...prev,
          [pid]: "Select at least one proposed change to apply.",
        }));
        return;
      }

      const conflict = checkOpenModalDirtyConflict(proposal, openModalState);
      if (conflict) {
        setProposalErrors((prev) => ({ ...prev, [pid]: conflict }));
        return;
      }

      clearProposalError(pid);
      setBusyProposalIds((prev) => ({ ...prev, [pid]: "apply" }));
      try {
        const payloadEdited = buildEditedValuesPayload(
          selectedChangeIds,
          editedValuesMap,
          proposal.changes
        );
        const resp = await workspaceGmApi.applyWorkspaceGmProposal(
          messageId,
          pid,
          {
            selected_change_ids: selectedChangeIds,
            edited_values: payloadEdited,
          }
        );
        replaceMessageProposal(resp.message_id, resp.proposal);
        await onProposalApplied(resp);
      } catch (err) {
        const msg =
          err instanceof Error
            ? err.message
            : "Failed to apply proposal changes.";
        setProposalErrors((prev) => ({ ...prev, [pid]: msg }));
      } finally {
        setBusyProposalIds((prev) => {
          const next = { ...prev };
          delete next[pid];
          return next;
        });
      }
    },
    [
      busyProposalIds,
      clearProposalError,
      onProposalApplied,
      openModalState,
      replaceMessageProposal,
    ]
  );

  const dismissProposal = useCallback(
    async (messageId: string, proposalId: string) => {
      if (busyProposalIds[proposalId]) return;
      clearProposalError(proposalId);
      setBusyProposalIds((prev) => ({ ...prev, [proposalId]: "dismiss" }));
      try {
        const resp = await workspaceGmApi.dismissWorkspaceGmProposal(
          messageId,
          proposalId
        );
        replaceMessageProposal(resp.message_id, resp.proposal);
      } catch (err) {
        const msg =
          err instanceof Error ? err.message : "Failed to dismiss proposal.";
        setProposalErrors((prev) => ({ ...prev, [proposalId]: msg }));
      } finally {
        setBusyProposalIds((prev) => {
          const next = { ...prev };
          delete next[proposalId];
          return next;
        });
      }
    },
    [busyProposalIds, clearProposalError, replaceMessageProposal]
  );

  return {
    busyProposalIds,
    proposalErrors,
    clearProposalError,
    applyProposal,
    dismissProposal,
  };
}
