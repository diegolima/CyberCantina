import { useEffect, useRef } from "react";
import type React from "react";
import type {
  CampaignChapterRecord,
  ChapterLengthPreset,
  ChapterPovMode,
} from "../../types";
import type { TurnTreeNodeLike } from "../../utils/turnTree";
import {
  getEligibleSplitAfterTurns,
  resolveChapterRegenMetadata,
  resolveNextSplitAfterTurnId,
  shouldResetChapterUiState,
} from "./chapterHelpers";

export interface UseStoryChapterSyncOptions {
  selectedChapter: CampaignChapterRecord | null;
  activeBranchTurns: readonly TurnTreeNodeLike[];
  setIsEditing: React.Dispatch<React.SetStateAction<boolean>>;
  setShowMetaFields: React.Dispatch<React.SetStateAction<boolean>>;
  setSavedJustNow: React.Dispatch<React.SetStateAction<boolean>>;
  setPendingExitAction: React.Dispatch<React.SetStateAction<(() => void) | null>>;
  setShowRegenPanel: React.Dispatch<React.SetStateAction<boolean>>;
  setConfirmOverwriteEdits: React.Dispatch<React.SetStateAction<boolean>>;
  setConfirmReopen: React.Dispatch<React.SetStateAction<boolean>>;
  setRegenPov: React.Dispatch<React.SetStateAction<ChapterPovMode>>;
  setRegenLength: React.Dispatch<React.SetStateAction<ChapterLengthPreset>>;
  setRegenSteering: React.Dispatch<React.SetStateAction<string>>;
  setRegenRouteOverride: React.Dispatch<React.SetStateAction<string>>;
  setBoundaryEndTurnId: React.Dispatch<React.SetStateAction<string>>;
  setSplitAfterTurnId: React.Dispatch<React.SetStateAction<string>>;
}

/** Synchronize StoryChaptersTab local edit/regen/boundary state across chapter selection and in-place updates. */
export function useStoryChapterSync({
  selectedChapter,
  activeBranchTurns,
  setIsEditing,
  setShowMetaFields,
  setSavedJustNow,
  setPendingExitAction,
  setShowRegenPanel,
  setConfirmOverwriteEdits,
  setConfirmReopen,
  setRegenPov,
  setRegenLength,
  setRegenSteering,
  setRegenRouteOverride,
  setBoundaryEndTurnId,
  setSplitAfterTurnId,
}: UseStoryChapterSyncOptions): void {
  const selectedId = selectedChapter?.id ?? null;
  const prevChapterIdRef = useRef<string | null>(selectedId);

  useEffect(() => {
    if (!shouldResetChapterUiState(prevChapterIdRef.current, selectedId)) return;
    prevChapterIdRef.current = selectedId;
    setIsEditing(false);
    setShowMetaFields(false);
    setSavedJustNow(false);
    setPendingExitAction(null);
    setShowRegenPanel(false);
    setConfirmOverwriteEdits(false);
    setConfirmReopen(false);
    setRegenRouteOverride("auto");
  }, [
    selectedId,
    setIsEditing,
    setShowMetaFields,
    setSavedJustNow,
    setPendingExitAction,
    setShowRegenPanel,
    setConfirmOverwriteEdits,
    setConfirmReopen,
    setRegenRouteOverride,
  ]);

  const povMode = selectedChapter?.pov_mode;
  const lengthPreset = selectedChapter?.length_preset;
  const steeringNote = selectedChapter?.steering_note;

  useEffect(() => {
    if (!selectedId || !povMode || !lengthPreset || steeringNote === undefined) {
      return;
    }
    const synced = resolveChapterRegenMetadata({
      pov_mode: povMode,
      length_preset: lengthPreset,
      steering_note: steeringNote,
    });
    if (!synced) return;
    setRegenPov(synced.povMode);
    setRegenLength(synced.lengthPreset);
    setRegenSteering(synced.steeringNote);
    setRegenRouteOverride(synced.regenRouteOverride);
  }, [
    selectedId,
    povMode,
    lengthPreset,
    steeringNote,
    setRegenPov,
    setRegenLength,
    setRegenSteering,
    setRegenRouteOverride,
  ]);

  const startTurnId = selectedChapter?.start_turn_id ?? "";
  const endTurnId = selectedChapter?.end_turn_id ?? "";
  const splitChapterRef = useRef<string | null>(selectedId);

  useEffect(() => {
    if (!selectedId) {
      splitChapterRef.current = null;
      setBoundaryEndTurnId("");
      setSplitAfterTurnId("");
      return;
    }
    const chapterChanged = splitChapterRef.current !== selectedId;
    splitChapterRef.current = selectedId;
    setBoundaryEndTurnId(endTurnId);
    const eligible = getEligibleSplitAfterTurns(activeBranchTurns, {
      start_turn_id: startTurnId,
      end_turn_id: endTurnId,
    });
    setSplitAfterTurnId((prev) =>
      resolveNextSplitAfterTurnId(eligible, prev, chapterChanged)
    );
  }, [
    selectedId,
    startTurnId,
    endTurnId,
    activeBranchTurns,
    setBoundaryEndTurnId,
    setSplitAfterTurnId,
  ]);
}
