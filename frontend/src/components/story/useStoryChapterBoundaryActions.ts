import { useCallback } from "react";
import { api } from "../../api";
import type { CampaignChapterRecord, CampaignStateBundle } from "../../types";

export interface UseStoryChapterBoundaryActionsParams {
  campaignId: string;
  selectedChapter: CampaignChapterRecord | null;
  boundaryEndTurnId: string;
  splitAfterTurnId: string;
  busyAction: boolean;
  setBusyAction: React.Dispatch<React.SetStateAction<boolean>>;
  setErrorMsg: React.Dispatch<React.SetStateAction<string | null>>;
  setShowBoundaryTools: React.Dispatch<React.SetStateAction<boolean>>;
  setConfirmReopen: React.Dispatch<React.SetStateAction<boolean>>;
  onSelectChapterId: (chapterId: string | null) => void;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

/**
 * Encapsulate chapter boundary mutations (move end turn, split, merge, reopen) for StoryChaptersTab.
 */
export function useStoryChapterBoundaryActions({
  campaignId,
  selectedChapter,
  boundaryEndTurnId,
  splitAfterTurnId,
  busyAction,
  setBusyAction,
  setErrorMsg,
  setShowBoundaryTools,
  setConfirmReopen,
  onSelectChapterId,
  onCampaignBundleChange,
}: UseStoryChapterBoundaryActionsParams) {
  const handleApplyBoundary = useCallback(async () => {
    if (!selectedChapter || !boundaryEndTurnId || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.updateCampaignChapterBoundary(
        campaignId,
        selectedChapter.id,
        boundaryEndTurnId,
      );
      onCampaignBundleChange?.(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  }, [
    selectedChapter,
    boundaryEndTurnId,
    busyAction,
    campaignId,
    onCampaignBundleChange,
    setBusyAction,
    setErrorMsg,
  ]);

  const handleSplitChapter = useCallback(async () => {
    if (!selectedChapter || !splitAfterTurnId || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.splitCampaignChapter(
        campaignId,
        selectedChapter.id,
        splitAfterTurnId,
      );
      onCampaignBundleChange?.(updated);
      setShowBoundaryTools(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  }, [
    selectedChapter,
    splitAfterTurnId,
    busyAction,
    campaignId,
    onCampaignBundleChange,
    setBusyAction,
    setErrorMsg,
    setShowBoundaryTools,
  ]);

  const handleMergeChapter = useCallback(
    async (dir: "prev" | "next") => {
      if (!selectedChapter || busyAction) return;
      setBusyAction(true);
      setErrorMsg(null);
      try {
        const updated = await api.mergeCampaignChapters(
          campaignId,
          selectedChapter.id,
          dir,
        );
        onCampaignBundleChange?.(updated);
        setShowBoundaryTools(false);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        setBusyAction(false);
      }
    },
    [
      selectedChapter,
      busyAction,
      campaignId,
      onCampaignBundleChange,
      setBusyAction,
      setErrorMsg,
      setShowBoundaryTools,
    ],
  );

  const handleReopenChapter = useCallback(async () => {
    if (!selectedChapter || !selectedChapter.is_latest_on_branch || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.deleteCampaignChapter(
        campaignId,
        selectedChapter.id,
      );
      onCampaignBundleChange?.(updated);
      setConfirmReopen(false);
      onSelectChapterId(
        updated.chapters?.[updated.chapters.length - 1]?.id ?? null,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  }, [
    selectedChapter,
    busyAction,
    campaignId,
    onCampaignBundleChange,
    setBusyAction,
    setErrorMsg,
    setConfirmReopen,
    onSelectChapterId,
  ]);

  return {
    handleApplyBoundary,
    handleSplitChapter,
    handleMergeChapter,
    handleReopenChapter,
  };
}
