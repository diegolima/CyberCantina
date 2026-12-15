import { useState } from "react";
import type {
  ActiveSlashCommand,
  AppliedProseHintRecord,
  CampaignTurnSendOptions,
  CharacterChoiceSet,
  ComposerTrayId,
  DiceMode,
  ProseGuidanceEntry,
  TurnNodeRecord,
} from "../../../types";
import {
  cloneProseGuidanceEntries,
  pruneEmptyProseGuidanceEntries,
  stripAutoGuidanceLinesForEdit,
} from "../../../utils/proseGuidance";
import {
  inferNarratorTurnOptions,
  resolveReplayWaitDurationMinutes,
  type StashedComposerDraft,
} from "../stage/chatStageHelpers";

export interface UseTurnEditAndActionsParams {
  isBusy: boolean;
  editingTurn: TurnNodeRecord | null;
  setEditingTurn: React.Dispatch<React.SetStateAction<TurnNodeRecord | null>>;
  stashedDraftRef: React.MutableRefObject<StashedComposerDraft | null>;
  handleCancelEditRef: React.MutableRefObject<() => void>;
  inputText: string;
  setInputText: React.Dispatch<React.SetStateAction<string>>;
  activeSlash: ActiveSlashCommand | null;
  setActiveSlash: React.Dispatch<React.SetStateAction<ActiveSlashCommand | null>>;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
  setDiceOverride: React.Dispatch<React.SetStateAction<string>>;
  stagedChoices: Record<string, CharacterChoiceSet>;
  setStagedChoices: React.Dispatch<React.SetStateAction<Record<string, CharacterChoiceSet>>>;
  setActiveChoiceCharId: React.Dispatch<React.SetStateAction<string>>;
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  setSlashCursorPos: React.Dispatch<React.SetStateAction<number>>;
  setSubmitSlashError: React.Dispatch<React.SetStateAction<string | null>>;
  setSlashPickerDismissed: React.Dispatch<React.SetStateAction<boolean>>;
  setOpenTurnPopover: React.Dispatch<
    React.SetStateAction<{ turnId: string; kind: "model" | "swipe" } | null>
  >;
  resetMagicWand: () => void;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  onSendTurn: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  onCheckoutTurn: (turnId: string) => Promise<void> | void;
  onDeleteLastTurn?: () => Promise<void> | void;
  stagedProseGuidanceRef: React.MutableRefObject<ProseGuidanceEntry[]>;
  hydrateProseGuidance: (
    guidance: string | null | undefined,
    appliedHints?: readonly AppliedProseHintRecord[] | null
  ) => void;
  restoreProseGuidance: (entries: readonly ProseGuidanceEntry[]) => void;
  clearProseGuidance: () => void;
}

export function buildReplayTurnOptions(
  turn: TurnNodeRecord,
  routeOverrideRuleId?: string
): CampaignTurnSendOptions {
  const savedGuidance = turn.pre_turn?.prose_guidance ?? null;
  const savedAppliedHints = (turn.pre_turn?.applied_prose_hints ?? []).map(
    (hint) => ({ ...hint, avoided_on_turn: null })
  );
  const narratorOpts = inferNarratorTurnOptions(turn);
  if (narratorOpts.isNarrator) {
    return {
      userMessage: turn.user_message,
      parentTurnId: turn.parent_turn_id!,
      diceMode: "disabled",
      narrativeMode: narratorOpts.narrativeMode,
      narratorDirective: narratorOpts.narratorDirective,
      durationMinutes:
        narratorOpts.narrativeMode === "advance"
          ? resolveReplayWaitDurationMinutes(turn, narratorOpts.durationMinutes)
          : narratorOpts.durationMinutes,
      ...(routeOverrideRuleId ? { routeOverrideRuleId } : {}),
      proseGuidance: savedGuidance,
      ...(savedAppliedHints.length > 0
        ? { appliedProseHints: savedAppliedHints }
        : {}),
    };
  }

  const legacyForced = turn.pre_turn?.resolved_roll?.is_manual_override;
  const savedMode: DiceMode =
    turn.pre_turn?.dice_mode ?? (legacyForced ? "forced" : "auto");
  const savedManual =
    turn.pre_turn?.manual_dice_value ??
    (legacyForced ? turn.pre_turn?.resolved_roll?.d20_raw ?? null : null);

  return {
    userMessage: turn.user_message,
    parentTurnId: turn.parent_turn_id!,
    diceMode: savedMode,
    manualDiceOverride: savedMode === "forced" ? savedManual : null,
    characterChoices: turn.pre_turn?.character_choices,
    partyAction: turn.pre_turn?.party_action ?? null,
    ...(routeOverrideRuleId ? { routeOverrideRuleId } : {}),
    proseGuidance: savedGuidance,
    ...(savedAppliedHints.length > 0
      ? { appliedProseHints: savedAppliedHints }
      : {}),
    ...(turn.pre_turn?.threshold_target_location_id &&
    turn.pre_turn?.threshold_contact_mode === "knock"
      ? { thresholdTargetLocationId: turn.pre_turn.threshold_target_location_id }
      : {}),
    ...(turn.pre_turn?.is_search_action
      ? {
          searchAction: true,
          searchFocus: turn.pre_turn.search_focus ?? null,
        }
      : {}),
  };
}

export function useTurnEditAndActions({
  isBusy,
  editingTurn,
  setEditingTurn,
  stashedDraftRef,
  handleCancelEditRef,
  inputText,
  setInputText,
  activeSlash,
  setActiveSlash,
  diceMode,
  setDiceMode,
  diceOverride,
  setDiceOverride,
  stagedChoices,
  setStagedChoices,
  setActiveChoiceCharId,
  activeTray,
  setActiveTray,
  setSlashCursorPos,
  setSubmitSlashError,
  setSlashPickerDismissed,
  setOpenTurnPopover,
  resetMagicWand,
  textareaRef,
  onSendTurn,
  onCheckoutTurn,
  onDeleteLastTurn,
  stagedProseGuidanceRef,
  hydrateProseGuidance,
  restoreProseGuidance,
  clearProseGuidance,
}: UseTurnEditAndActionsParams) {
  const [isDeletingTurn, setIsDeletingTurn] = useState(false);

  const handleStartEdit = (turn: TurnNodeRecord) => {
    setOpenTurnPopover(null);
    if (isBusy || isDeletingTurn || !turn.parent_turn_id) return;

    const hasStagedGuidance = pruneEmptyProseGuidanceEntries(
      stagedProseGuidanceRef.current
    ).some((entry) => entry.source !== "auto");

    if (
      !editingTurn &&
      (inputText.trim() !== "" ||
        activeSlash !== null ||
        Object.keys(stagedChoices).length > 0 ||
        hasStagedGuidance)
    ) {
      stashedDraftRef.current = {
        inputText,
        activeSlash,
        diceMode,
        diceOverride,
        stagedChoices: structuredClone(stagedChoices),
        stagedProseGuidance: cloneProseGuidanceEntries(
          stagedProseGuidanceRef.current
        ),
      };
    }

    const savedGuidance = stripAutoGuidanceLinesForEdit(
      turn.pre_turn?.prose_guidance?.trim() || null,
      turn.pre_turn?.applied_prose_hints
    );
    hydrateProseGuidance(savedGuidance, turn.pre_turn?.applied_prose_hints);

    setEditingTurn(turn);
    setActiveSlash(null);
    setInputText(turn.user_message);
    setSlashCursorPos(turn.user_message.length);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);

    const legacyForced = turn.pre_turn?.resolved_roll?.is_manual_override;
    const initialMode: DiceMode =
      turn.pre_turn?.dice_mode ?? (legacyForced ? "forced" : "auto");
    const initialVal =
      turn.pre_turn?.manual_dice_value ??
      (legacyForced ? turn.pre_turn?.resolved_roll?.d20_raw ?? null : null);
    setDiceMode(initialMode);
    setDiceOverride(initialVal != null ? String(initialVal) : "");

    if (
      turn.pre_turn?.character_choices &&
      Object.keys(turn.pre_turn.character_choices).length > 0
    ) {
      setStagedChoices(structuredClone(turn.pre_turn.character_choices));
      const firstCharId = Object.keys(turn.pre_turn.character_choices)[0];
      if (firstCharId) {
        setActiveChoiceCharId(firstCharId);
      }
      setActiveTray("choices");
    } else {
      setStagedChoices({});
      if (activeTray === "choices") {
        setActiveTray("none");
      }
    }

    resetMagicWand();
    setTimeout(() => {
      textareaRef.current?.focus();
      textareaRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }, 0);
  };

  const handleCancelEdit = () => {
    setEditingTurn(null);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    resetMagicWand();

    if (stashedDraftRef.current) {
      setActiveSlash(stashedDraftRef.current.activeSlash);
      setInputText(stashedDraftRef.current.inputText);
      setSlashCursorPos(stashedDraftRef.current.inputText.length);
      setDiceMode(stashedDraftRef.current.diceMode);
      setDiceOverride(stashedDraftRef.current.diceOverride);
      setStagedChoices(stashedDraftRef.current.stagedChoices);
      restoreProseGuidance(stashedDraftRef.current.stagedProseGuidance);
      stashedDraftRef.current = null;
    } else {
      setActiveSlash(null);
      setInputText("");
      setSlashCursorPos(0);
      setDiceMode("auto");
      setDiceOverride("");
      setStagedChoices({});
      clearProseGuidance();
      setActiveTray("none");
    }
  };
  handleCancelEditRef.current = handleCancelEdit;

  const handleDeleteLast = async () => {
    if (isBusy || isDeletingTurn || !onDeleteLastTurn) return;
    setIsDeletingTurn(true);
    try {
      handleCancelEdit();
      await onDeleteLastTurn();
    } finally {
      setIsDeletingTurn(false);
    }
  };

  const handleBranchFromTurn = async (turn: TurnNodeRecord) => {
    setOpenTurnPopover(null);
    if (isBusy || isDeletingTurn) return;
    if (editingTurn) handleCancelEdit();
    await onCheckoutTurn(turn.id);
    window.setTimeout(() => {
      textareaRef.current?.focus();
      textareaRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }, 0);
  };

  const buildReplayOptions = (
    turn: TurnNodeRecord,
    routeOverrideRuleId?: string
  ): CampaignTurnSendOptions => buildReplayTurnOptions(turn, routeOverrideRuleId);

  const handleSwipeRegenerate = (turn: TurnNodeRecord) => {
    setOpenTurnPopover(null);
    if (isBusy || isDeletingTurn || !turn.parent_turn_id) return;
    onSendTurn(buildReplayOptions(turn));
  };

  const handleRetryWithRoute = (turn: TurnNodeRecord, ruleId: string) => {
    setOpenTurnPopover(null);
    if (isBusy || isDeletingTurn || !turn.parent_turn_id) return;
    onSendTurn(buildReplayOptions(turn, ruleId));
  };

  return {
    isDeletingTurn,
    handleStartEdit,
    handleCancelEdit,
    handleDeleteLast,
    handleBranchFromTurn,
    handleSwipeRegenerate,
    handleRetryWithRoute,
  };
}
