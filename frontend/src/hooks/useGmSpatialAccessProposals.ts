import { useCallback } from "react";
import type React from "react";
import { gmApi } from "../api/gm";
import type {
  CampaignStateBundle,
  GmChatMessage,
  GmSpatialAccessProposal,
  GmSpatialAccessProposalDraft,
} from "../types";

export interface UseGmSpatialAccessProposalsOptions {
  campaignId: string;
  prevCampaignIdRef: React.MutableRefObject<string>;
  isMountedRef: React.MutableRefObject<boolean>;
  savingProposalId: string | null;
  setSavingProposalId: React.Dispatch<React.SetStateAction<string | null>>;
  setProposalErrors: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setMessages: React.Dispatch<React.SetStateAction<GmChatMessage[]>>;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function useGmSpatialAccessProposals({
  campaignId,
  prevCampaignIdRef,
  isMountedRef,
  savingProposalId,
  setSavingProposalId,
  setProposalErrors,
  setMessages,
  onCampaignBundleChange,
}: UseGmSpatialAccessProposalsOptions) {
  const updateSpatialAccessProposalInMessage = useCallback(
    (
      messageId: string,
      updater: (proposals: GmSpatialAccessProposal[]) => GmSpatialAccessProposal[]
    ) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? { ...m, spatial_access_proposals: updater(m.spatial_access_proposals ?? []) }
            : m
        )
      );
    },
    [setMessages]
  );

  const confirmSpatialAccessProposal = useCallback(
    async (
      messageId: string,
      proposalId: string,
      draft: GmSpatialAccessProposalDraft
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
        const res = await gmApi.confirmGmSpatialAccessProposal(
          reqCampaignId,
          proposalId,
          { proposal_message_id: messageId, draft }
        );
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateSpatialAccessProposalInMessage(messageId, (existing) =>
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
            : "Could not apply spatial access changes.";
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
      updateSpatialAccessProposalInMessage,
    ]
  );

  const cancelSpatialAccessProposal = useCallback(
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
        const res = await gmApi.cancelGmSpatialAccessProposal(reqCampaignId, proposalId);
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateSpatialAccessProposalInMessage(messageId, (existing) =>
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
            : "Could not cancel spatial access proposal.";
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
      updateSpatialAccessProposalInMessage,
    ]
  );

  return {
    confirmSpatialAccessProposal,
    cancelSpatialAccessProposal,
  };
}
