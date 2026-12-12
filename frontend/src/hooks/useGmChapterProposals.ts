import { useCallback } from "react";
import type React from "react";
import { gmApi } from "../api/gm";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  GmChapterProposal,
  GmChatMessage,
} from "../types";
import { canConfirmChapterProposal } from "../utils/gmChapterDiff";

export interface UseGmChapterProposalsOptions {
  campaignId: string;
  prevCampaignIdRef: React.MutableRefObject<string>;
  isMountedRef: React.MutableRefObject<boolean>;
  savingProposalId: string | null;
  setSavingProposalId: React.Dispatch<React.SetStateAction<string | null>>;
  setProposalErrors: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setMessages: React.Dispatch<React.SetStateAction<GmChatMessage[]>>;
  dirtyChapterId?: string | null;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onChapterUpdated?: (chapter: CampaignChapterRecord) => void;
}

export function useGmChapterProposals({
  campaignId,
  prevCampaignIdRef,
  isMountedRef,
  savingProposalId,
  setSavingProposalId,
  setProposalErrors,
  setMessages,
  dirtyChapterId,
  onCampaignBundleChange,
  onChapterUpdated,
}: UseGmChapterProposalsOptions) {
  const updateChapterProposalInMessage = useCallback(
    (
      messageId: string,
      updater: (proposals: GmChapterProposal[]) => GmChapterProposal[]
    ) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? { ...m, chapter_proposals: updater(m.chapter_proposals ?? []) }
            : m
        )
      );
    },
    [setMessages]
  );

  const confirmChapterProposal = useCallback(
    async (
      messageId: string,
      proposal: GmChapterProposal,
      selectedChangeIds: string[],
      editedValues: Record<string, string>
    ) => {
      const reqCampaignId = campaignId;
      if (savingProposalId || prevCampaignIdRef.current !== reqCampaignId) return;

      const guard = canConfirmChapterProposal(proposal, dirtyChapterId);
      if (!guard.allowed) {
        setProposalErrors((prev) => ({
          ...prev,
          [proposal.id]:
            guard.reason ??
            "Save or discard your unsaved edits in Story before applying.",
        }));
        return;
      }

      setSavingProposalId(proposal.id);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposal.id];
        return next;
      });
      try {
        const res = await gmApi.confirmGmChapterProposal(
          reqCampaignId,
          proposal.id,
          {
            proposal_message_id: messageId,
            selected_change_ids: selectedChangeIds,
            edited_values: editedValues,
          }
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateChapterProposalInMessage(messageId, (existing) =>
          existing.map((prop) =>
            prop.id === proposal.id ? res.proposal : prop
          )
        );
        onCampaignBundleChange?.(res.bundle);
        onChapterUpdated?.(res.chapter);
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not apply chapter proposal.";
        setProposalErrors((prev) => ({ ...prev, [proposal.id]: detail }));
      } finally {
        if (isMountedRef.current && prevCampaignIdRef.current === reqCampaignId) {
          setSavingProposalId(null);
        }
      }
    },
    [
      campaignId,
      dirtyChapterId,
      isMountedRef,
      onCampaignBundleChange,
      onChapterUpdated,
      prevCampaignIdRef,
      savingProposalId,
      setProposalErrors,
      setSavingProposalId,
      updateChapterProposalInMessage,
    ]
  );

  const cancelChapterProposal = useCallback(
    async (messageId: string, proposalId: string) => {
      const reqCampaignId = campaignId;
      if (savingProposalId || prevCampaignIdRef.current !== reqCampaignId) return;
      setSavingProposalId(proposalId);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
      try {
        const res = await gmApi.cancelGmChapterProposal(
          reqCampaignId,
          proposalId
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateChapterProposalInMessage(messageId, (existing) =>
          existing.map((prop) => (prop.id === proposalId ? res.proposal : prop))
        );
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not dismiss chapter proposal.";
        setProposalErrors((prev) => ({ ...prev, [proposalId]: detail }));
      } finally {
        if (isMountedRef.current && prevCampaignIdRef.current === reqCampaignId) {
          setSavingProposalId(null);
        }
      }
    },
    [
      campaignId,
      isMountedRef,
      prevCampaignIdRef,
      savingProposalId,
      setProposalErrors,
      setSavingProposalId,
      updateChapterProposalInMessage,
    ]
  );

  return {
    confirmChapterProposal,
    cancelChapterProposal,
  };
}
