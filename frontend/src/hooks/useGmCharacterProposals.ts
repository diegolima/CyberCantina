import { useCallback } from "react";
import type React from "react";
import { gmApi } from "../api/gm";
import type {
  CampaignStateBundle,
  GmCharacterProposal,
  GmCharacterProposalDraft,
  GmChatMessage,
} from "../types";

export interface UseGmCharacterProposalsOptions {
  campaignId: string;
  prevCampaignIdRef: React.MutableRefObject<string>;
  isMountedRef: React.MutableRefObject<boolean>;
  savingProposalId: string | null;
  setSavingProposalId: React.Dispatch<React.SetStateAction<string | null>>;
  setProposalErrors: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setMessages: React.Dispatch<React.SetStateAction<GmChatMessage[]>>;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function useGmCharacterProposals({
  campaignId,
  prevCampaignIdRef,
  isMountedRef,
  savingProposalId,
  setSavingProposalId,
  setProposalErrors,
  setMessages,
  onCampaignBundleChange,
}: UseGmCharacterProposalsOptions) {
  const updateCharacterProposalInMessage = useCallback(
    (
      messageId: string,
      updater: (proposals: GmCharacterProposal[]) => GmCharacterProposal[]
    ) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? { ...m, character_proposals: updater(m.character_proposals ?? []) }
            : m
        )
      );
    },
    [setMessages]
  );

  const confirmCharacterProposal = useCallback(
    async (
      messageId: string,
      proposalId: string,
      draft: GmCharacterProposalDraft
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
        const res = await gmApi.confirmGmCharacterProposal(
          reqCampaignId,
          proposalId,
          { proposal_message_id: messageId, draft }
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateCharacterProposalInMessage(messageId, (existing) =>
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
            : "Could not create NPC from proposal.";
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
      updateCharacterProposalInMessage,
    ]
  );

  const cancelCharacterProposal = useCallback(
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
        const res = await gmApi.cancelGmCharacterProposal(reqCampaignId, proposalId);
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateCharacterProposalInMessage(messageId, (existing) =>
          existing.map((prop) =>
            prop.id === proposalId
              ? res.proposal ?? { ...prop, status: "cancelled" }
              : prop
          )
        );
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not cancel NPC proposal.";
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
      updateCharacterProposalInMessage,
    ]
  );

  return {
    confirmCharacterProposal,
    cancelCharacterProposal,
  };
}
