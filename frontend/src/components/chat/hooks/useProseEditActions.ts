import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { proseEditApi } from "../../../api/proseEdit";
import type {
  CampaignStateBundle,
  ProseReplaceApplyResponse,
  ProseReplaceModalConfig,
  ProseReplaceTurnEditItem,
  ProseReplaceUndoItem,
  TurnFeedProseEditConfig,
} from "../../../types";
import { patchTurnProseEditsInBundle } from "../../../utils/turnDelta";

export interface UseProseEditActionsParams {
  bundle: CampaignStateBundle;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onCancelPromptEdit?: () => void;
  bumpDiagnosticsRefreshNonce?: () => void;
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) {
    return err.message.trim();
  }
  return fallback;
}

export function useProseEditActions({
  bundle,
  onCampaignBundleChange,
  onCancelPromptEdit,
  bumpDiagnosticsRefreshNonce,
}: UseProseEditActionsParams) {
  const [tweakingTurnId, setTweakingTurnId] = useState<string | null>(null);
  const [isSavingProse, setIsSavingProse] = useState(false);
  const [proseEditError, setProseEditError] = useState<string | null>(null);
  const [revertingTurnId, setRevertingTurnId] = useState<string | null>(null);
  const [lastReplaceUndoSnapshot, setLastReplaceUndoSnapshot] = useState<
    ProseReplaceUndoItem[] | null
  >(null);
  const [isUndoingReplace, setIsUndoingReplace] = useState(false);
  const [replaceUndoError, setReplaceUndoError] = useState<string | null>(null);

  const bundleRef = useRef(bundle);
  bundleRef.current = bundle;
  const onBundleChangeRef = useRef(onCampaignBundleChange);
  onBundleChangeRef.current = onCampaignBundleChange;
  const onCancelPromptEditRef = useRef(onCancelPromptEdit);
  onCancelPromptEditRef.current = onCancelPromptEdit;
  const bumpRefreshRef = useRef(bumpDiagnosticsRefreshNonce);
  bumpRefreshRef.current = bumpDiagnosticsRefreshNonce;

  const campaignId = bundle.campaign.id;
  const activeLeafTurnId = bundle.campaign.active_leaf_turn_id ?? null;

  useEffect(() => {
    setTweakingTurnId(null);
    setProseEditError(null);
  }, [campaignId, activeLeafTurnId]);

  useEffect(() => {
    setLastReplaceUndoSnapshot(null);
    setReplaceUndoError(null);
  }, [campaignId]);

  const startTweak = useCallback((turnId: string) => {
    onCancelPromptEditRef.current?.();
    setProseEditError(null);
    setTweakingTurnId(turnId);
  }, []);

  const cancelTweak = useCallback(() => {
    setTweakingTurnId(null);
    setProseEditError(null);
  }, []);

  const saveTweak = useCallback(async (turnId: string, rawProse: string) => {
    const trimmed = rawProse.trim();
    if (!trimmed) {
      setProseEditError("Prose cannot be empty.");
      return;
    }
    setIsSavingProse(true);
    setProseEditError(null);
    try {
      const res = await proseEditApi.updateTurnProse(
        bundleRef.current.campaign.id,
        turnId,
        rawProse,
      );
      const patched = patchTurnProseEditsInBundle(
        bundleRef.current,
        [res.turn],
        res.prose_variety_summary,
      );
      if (patched) onBundleChangeRef.current?.(patched);
      bumpRefreshRef.current?.();
      setTweakingTurnId(null);
    } catch (err) {
      setProseEditError(getErrorMessage(err, "Failed to save prose edit."));
    } finally {
      setIsSavingProse(false);
    }
  }, []);

  const revertTweak = useCallback(async (turnId: string) => {
    setRevertingTurnId(turnId);
    setProseEditError(null);
    try {
      const res = await proseEditApi.revertTurnProse(
        bundleRef.current.campaign.id,
        turnId,
      );
      const patched = patchTurnProseEditsInBundle(
        bundleRef.current,
        [res.turn],
        res.prose_variety_summary,
      );
      if (patched) onBundleChangeRef.current?.(patched);
      bumpRefreshRef.current?.();
      setTweakingTurnId((prev) => (prev === turnId ? null : prev));
    } catch (err) {
      setProseEditError(getErrorMessage(err, "Failed to revert prose."));
    } finally {
      setRevertingTurnId(null);
    }
  }, []);

  const applyProseReplace = useCallback(
    async (
      edits: ProseReplaceTurnEditItem[],
    ): Promise<ProseReplaceApplyResponse> => {
      setReplaceUndoError(null);
      const res = await proseEditApi.applyProseReplace(
        bundleRef.current.campaign.id,
        edits,
      );
      const patched = patchTurnProseEditsInBundle(
        bundleRef.current,
        res.updated_turns,
        res.prose_variety_summary,
      );
      if (patched) onBundleChangeRef.current?.(patched);
      setLastReplaceUndoSnapshot(
        res.undo_snapshot.length > 0 ? res.undo_snapshot : null,
      );
      bumpRefreshRef.current?.();
      return res;
    },
    [],
  );

  const undoLastProseReplace = useCallback(async () => {
    if (!lastReplaceUndoSnapshot || lastReplaceUndoSnapshot.length === 0) return;
    setIsUndoingReplace(true);
    setReplaceUndoError(null);
    try {
      const res = await proseEditApi.undoProseReplace(
        bundleRef.current.campaign.id,
        lastReplaceUndoSnapshot,
      );
      const patched = patchTurnProseEditsInBundle(
        bundleRef.current,
        res.updated_turns,
        res.prose_variety_summary,
      );
      if (patched) onBundleChangeRef.current?.(patched);
      setLastReplaceUndoSnapshot(null);
      bumpRefreshRef.current?.();
    } catch (err) {
      setReplaceUndoError(
        getErrorMessage(err, "Failed to undo last replace."),
      );
    } finally {
      setIsUndoingReplace(false);
    }
  }, [lastReplaceUndoSnapshot]);

  const dismissUndo = useCallback(() => {
    setLastReplaceUndoSnapshot(null);
    setReplaceUndoError(null);
  }, []);

  const turnFeedProseEdit = useMemo<TurnFeedProseEditConfig>(
    () => ({
      tweakingTurnId,
      isSavingProse,
      proseEditError,
      revertingTurnId,
      onStartTweak: startTweak,
      onCancelTweak: cancelTweak,
      onSaveTweak: saveTweak,
      onRevertTweak: revertTweak,
    }),
    [
      tweakingTurnId,
      isSavingProse,
      proseEditError,
      revertingTurnId,
      startTweak,
      cancelTweak,
      saveTweak,
      revertTweak,
    ],
  );

  const proseReplaceModalConfig = useMemo<ProseReplaceModalConfig>(
    () => ({
      lastUndoSnapshot: lastReplaceUndoSnapshot,
      isUndoing: isUndoingReplace,
      undoError: replaceUndoError,
      onApply: applyProseReplace,
      onUndoLast: undoLastProseReplace,
      onDismissUndo: dismissUndo,
    }),
    [
      lastReplaceUndoSnapshot,
      isUndoingReplace,
      replaceUndoError,
      applyProseReplace,
      undoLastProseReplace,
      dismissUndo,
    ],
  );

  return {
    tweakingTurnId,
    cancelTweak,
    turnFeedProseEdit,
    proseReplaceModalConfig,
  };
}
