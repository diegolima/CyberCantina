import { useCallback } from "react";
import type React from "react";
import { gmApi } from "../api/gm";
import type {
  CampaignStateBundle,
  GmChatMessage,
  GmMovementPlanProposalDraft,
  GmMovementProposal,
} from "../types";

export interface UseGmMovementProposalsOptions {
  campaignId: string;
  prevCampaignIdRef: React.MutableRefObject<string>;
  isMountedRef: React.MutableRefObject<boolean>;
  savingProposalId: string | null;
  setSavingProposalId: React.Dispatch<React.SetStateAction<string | null>>;
  setProposalErrors: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setMessages: React.Dispatch<React.SetStateAction<GmChatMessage[]>>;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function useGmMovementProposals({
  campaignId,
  prevCampaignIdRef,
  isMountedRef,
  savingProposalId,
  setSavingProposalId,
  setProposalErrors,
  setMessages,
  onCampaignBundleChange,
}: UseGmMovementProposalsOptions) {
  const updateMovementProposalInMessage = useCallback(
    (
      messageId: string,
      updater: (proposals: GmMovementProposal[]) => GmMovementProposal[]
    ) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? { ...m, movement_proposals: updater(m.movement_proposals ?? []) }
            : m
        )
      );
    },
    [setMessages]
  );

  const confirmMovementProposal = useCallback(
    async (
      messageId: string,
      proposalId: string,
      draft: GmMovementPlanProposalDraft
    ) => {
      const reqCampaignId = campaignId;
      if (savingProposalId || prevCampaignIdRef.current !== reqCampaignId) return;
      setSavingProposalId(proposalId);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
      try {
        const res = await gmApi.confirmGmMovementProposal(
          reqCampaignId,
          proposalId,
          {
            proposal_message_id: messageId,
            draft,
          }
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateMovementProposalInMessage(messageId, (existing) =>
          existing.map((prop) =>
            prop.id === proposalId
              ? res.proposal ?? { ...prop, status: "confirmed", draft }
              : prop
          )
        );
        onCampaignBundleChange?.(res.bundle);
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not apply movement plan proposal.";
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
      onCampaignBundleChange,
      prevCampaignIdRef,
      savingProposalId,
      setProposalErrors,
      setSavingProposalId,
      updateMovementProposalInMessage,
    ]
  );

  const cancelMovementProposal = useCallback(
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
        const res = await gmApi.cancelGmMovementProposal(
          reqCampaignId,
          proposalId
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateMovementProposalInMessage(messageId, (existing) =>
          existing.map((prop) => (prop.id === proposalId ? res.proposal : prop))
        );
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not dismiss movement plan proposal.";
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
      updateMovementProposalInMessage,
    ]
  );

  return {
    confirmMovementProposal,
    cancelMovementProposal,
  };
}
