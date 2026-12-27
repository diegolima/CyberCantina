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
  prevCampaignIdRef: React.MutableRefObject<string>;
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
  prevCampaignIdRef,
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
      const reqCampaignId = campaignId;
      if (
        isStreamingRef.current ||
        isCampaignStreaming ||
        draftingMessageId ||
        prevCampaignIdRef.current !== reqCampaignId
      ) {
        return;
      }
      setDraftingMessageId(messageId);
      setError(null);
      try {
        const res = await gmApi.draftGmCodexEntry(reqCampaignId, {
          message_id: messageId,
        });
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateProposalInMessage(res.message_id, (existing) => [
          ...existing,
          res.proposal,
        ]);
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        setError(
          err instanceof Error
            ? err.message
            : "Failed to draft a World Codex entry."
        );
      } finally {
        if (isMountedRef.current && prevCampaignIdRef.current === reqCampaignId) {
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
      prevCampaignIdRef,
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
      const reqCampaignId = campaignId;
      if (savingProposalId || prevCampaignIdRef.current !== reqCampaignId) return;
      setSavingProposalId(proposalId);
      setProposalErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
      try {
        const res = await gmApi.saveCampaignWorldLoreEntry(reqCampaignId, {
          draft,
          replace_lore_id: replaceLoreId,
          proposal_message_id: messageId,
          proposal_id: proposalId,
        });
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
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
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error
            ? err.message
            : "Could not save World Codex entry.";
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
      updateProposalInMessage,
    ]
  );

  const cancelCodexProposal = useCallback(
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
        const res = await gmApi.cancelGmProposal(reqCampaignId, proposalId);
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        updateProposalInMessage(messageId, (existing) =>
          existing.map((prop) => (prop.id === proposalId ? res.proposal : prop))
        );
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        const detail =
          err instanceof Error ? err.message : "Could not dismiss proposal.";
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
      updateProposalInMessage,
    ]
  );

  return {
    draftCodexEntry,
    confirmCodexProposal,
    cancelCodexProposal,
  };
}
