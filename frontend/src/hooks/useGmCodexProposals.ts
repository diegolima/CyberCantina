import { useCallback } from "react";
import type React from "react";
import { gmApi } from "../api/gm";
import type {
  CampaignStateBundle,
  GmChatMessage,
  GmCodexProposal,
  WorldLoreNodeDraft,
} from "../types";

export interface UseGmCodexProposalsOptions {
  campaignId: string;
  isCampaignStreaming: boolean;
  isStreamingRef: React.MutableRefObject<boolean>;
  isMountedRef: React.MutableRefObject<boolean>;
  draftingMessageId: string | null;
  savingProposalId: string | null;
  setDraftingMessageId: React.Dispatch<React.SetStateAction<string | null>>;
  setSavingProposalId: React.Dispatch<React.SetStateAction<string | null>>;
  setProposalErrors: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setError: React.Dispatch<React.SetStateAction<string | null>>;
  setMessages: React.Dispatch<React.SetStateAction<GmChatMessage[]>>;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function useGmCodexProposals({
  campaignId,
  isCampaignStreaming,
  isStreamingRef,
  isMountedRef,
  draftingMessageId,
  savingProposalId,
  setDraftingMessageId,
  setSavingProposalId,
  setProposalErrors,
  setError,
  setMessages,
  onCampaignBundleChange,
}: UseGmCodexProposalsOptions) {
  const updateProposalInMessage = useCallback(
    (
      messageId: string,
      updater: (proposals: GmCodexProposal[]) => GmCodexProposal[]
    ) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? { ...m, proposals: updater(m.proposals ?? []) }
            : m
        )
      );
    },
    [setMessages]
  );

  const draftCodexEntry = useCallback(
    async (messageId: string) => {
      if (isStreamingRef.current || isCampaignStreaming || draftingMessageId) {
        return;
      }
      setDraftingMessageId(messageId);
      setError(null);
      try {
        const res = await gmApi.draftGmCodexEntry(campaignId, {
          message_id: messageId,
        });
        if (!isMountedRef.current) return;
        updateProposalInMessage(res.message_id, (existing) => [
          ...existing,
          res.proposal,
        ]);
      } catch (err) {
        if (!isMountedRef.current) return;
        setError(
          err instanceof Error
            ? err.message
            : "Failed to draft a World Codex entry."
        );
      } finally {
        if (isMountedRef.current) {
          setDraftingMessageId(null);
        }
      }
    },
    [
      campaignId,
      draftingMessageId,
      isCampaignStreaming,
      isMountedRef,
      isStreamingRef,
      setDraftingMessageId,
      setError,
      updateProposalInMessage,
    ]
  );

  const confirmCodexProposal = useCallback(
    async (
      messageId: string,
      proposalId: string,
      draft: WorldLoreNodeDraft,
      replaceLoreId: string | null
    ) => {
      if (savingProposalId) return;
      setSavingProposalId(proposalId);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
      try {
        const res = await gmApi.saveCampaignWorldLoreEntry(campaignId, {
          draft,
          replace_lore_id: replaceLoreId,
          proposal_message_id: messageId,
          proposal_id: proposalId,
        });
        if (!isMountedRef.current) return;
        updateProposalInMessage(messageId, (existing) =>
          existing.map((prop) =>
            prop.id === proposalId
              ? res.proposal ?? {
                  ...prop,
                  status: "confirmed",
                  draft,
                  replace_lore_id: replaceLoreId,
                  saved_lore_id: res.saved_lore_id,
                }
              : prop
          )
        );
        onCampaignBundleChange?.(res.bundle);
      } catch (err) {
        if (!isMountedRef.current) return;
        const detail =
          err instanceof Error
            ? err.message
            : "Could not save World Codex entry.";
        setProposalErrors((prev) => ({ ...prev, [proposalId]: detail }));
      } finally {
        if (isMountedRef.current) {
          setSavingProposalId(null);
        }
      }
    },
    [
      campaignId,
      isMountedRef,
      onCampaignBundleChange,
      savingProposalId,
      setProposalErrors,
      setSavingProposalId,
      updateProposalInMessage,
    ]
  );

  const cancelCodexProposal = useCallback(
    async (messageId: string, proposalId: string) => {
      if (savingProposalId) return;
      setSavingProposalId(proposalId);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
      try {
        const res = await gmApi.cancelGmProposal(campaignId, proposalId);
        if (!isMountedRef.current) return;
        updateProposalInMessage(messageId, (existing) =>
          existing.map((prop) => (prop.id === proposalId ? res.proposal : prop))
        );
      } catch (err) {
        if (!isMountedRef.current) return;
        const detail =
          err instanceof Error ? err.message : "Could not dismiss proposal.";
        setProposalErrors((prev) => ({ ...prev, [proposalId]: detail }));
      } finally {
        if (isMountedRef.current) {
          setSavingProposalId(null);
        }
      }
    },
    [
      campaignId,
      isMountedRef,
      savingProposalId,
      setProposalErrors,
      setSavingProposalId,
      updateProposalInMessage,
    ]
  );

  return {
    draftCodexEntry,
    confirmCodexProposal,
    cancelCodexProposal,
  };
}
