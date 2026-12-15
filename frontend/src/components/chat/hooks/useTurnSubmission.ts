import { useMemo, useState } from "react";
import type React from "react";
import type {
  ActiveSlashCommand,
  AppliedProseHintRecord,
  CampaignStateBundle,
  CampaignTurnSendOptions,
  CharacterChoiceSet,
  CharacterRecord,
  ComposerPopoverId,
  ComposerTrayId,
  DecomposedUserMessage,
  DiceMode,
  FastMoveComposerProps,
  FastTravelReachabilityMap,
  NarrativeMode,
  NeighborLocationView,
  ProseGuidanceEntry,
  TurnNodeRecord,
  WorldRecord,
} from "../../../types";
import { resolveTravelTargetFromQuery } from "../../../utils/fastTravelRouting";
import {
  resolveKnockTargetFromQuery,
  type BlockedKnockTarget,
} from "../../../utils/knockSlashHelpers";
import {
  hasFastMoveClientBypass,
  isExitFastTravelCueEligible,
  loadFastMoveExitsPreference,
  saveFastMoveExitsPreference,
} from "../../../utils/fastTravelHelpers";
import { parseChoiceSlashCommand } from "../../../utils/choiceCommand";
import {
  extractClientNarratorGuidance,
  formatNarratorGuidanceLines,
} from "../../../utils/mentions";
import { cloneProseGuidanceEntries } from "../../../utils/proseGuidance";
import { isPartySlashCommand } from "../../../utils/partyCommand";
import { formatQuickExitMessage } from "../../../utils/partyHelpers";
import {
  resolveSlashCommandToken,
  validateSlashCommandInput,
  type SlashCommandAvailabilityContext,
} from "../../../utils/slashCommands";
import { formatWaitUserMessage } from "../composer/passTimeHelpers";
import {
  cleanStagedChoicesForSend,
  inferNarratorTurnOptions,
  type StashedComposerDraft,
} from "../stage/chatStageHelpers";

export interface UseTurnSubmissionParams {
  bundle?: CampaignStateBundle | null;
  blockedKnockTargets?: readonly BlockedKnockTarget[];
  isBusy: boolean;
  nextTurnRouteOverride: string | null;
  setNextTurnRouteOverride: React.Dispatch<React.SetStateAction<string | null>>;
  releaseStickyRoutePending: boolean;
  setReleaseStickyRoutePending: React.Dispatch<React.SetStateAction<boolean>>;
  onSendTurn: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  editingTurn: TurnNodeRecord | null;
  setEditingTurn: React.Dispatch<React.SetStateAction<TurnNodeRecord | null>>;
  stashedDraftRef: React.MutableRefObject<StashedComposerDraft | null>;
  inputText: string;
  setInputText: React.Dispatch<React.SetStateAction<string>>;
  inputTextRef: React.MutableRefObject<string>;
  activeSlash: ActiveSlashCommand | null;
  setActiveSlash: React.Dispatch<React.SetStateAction<ActiveSlashCommand | null>>;
  activeSlashRef: React.MutableRefObject<ActiveSlashCommand | null>;
  stagedChoices: Record<string, CharacterChoiceSet>;
  setStagedChoices: React.Dispatch<React.SetStateAction<Record<string, CharacterChoiceSet>>>;
  stagedChoicesRef: React.MutableRefObject<Record<string, CharacterChoiceSet>>;
  setActiveChoiceCharId: React.Dispatch<React.SetStateAction<string>>;
  totalStagedOptionsCount: number;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
  setDiceOverride: React.Dispatch<React.SetStateAction<string>>;
  customDirectiveText: string;
  setCustomDirectiveText: React.Dispatch<React.SetStateAction<string>>;
  setActivePopover: React.Dispatch<React.SetStateAction<ComposerPopoverId>>;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  setSlashCursorPos: React.Dispatch<React.SetStateAction<number>>;
  setSubmitSlashError: React.Dispatch<React.SetStateAction<string | null>>;
  setSlashPickerDismissed: React.Dispatch<React.SetStateAction<boolean>>;
  setMentionPickerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setMentionQuery: React.Dispatch<React.SetStateAction<string>>;
  setMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  searchCooldownRemaining: number;
  effectiveRawInput: string;
  cleanEffectiveRawInput: string;
  slashAvailabilityContext: SlashCommandAvailabilityContext;
  decomposedInput: DecomposedUserMessage;
  partyCommandState: { action: CampaignTurnSendOptions["partyAction"] | null; error: string | null };
  presentCharacters: CharacterRecord[];
  coLocatedPartyNpcs: string[];
  travelContext?: {
    world?: WorldRecord | null;
    reachability: FastTravelReachabilityMap;
    unavailableReason: string | null;
  };
  worldTimestamp?: string | null;
  resetMagicWand: () => void;
  openGmTalk: (initialPrompt?: string | null) => void;
  stagedProseGuidanceRef: React.MutableRefObject<ProseGuidanceEntry[]>;
  stageInlineProseGuidance: (lines: readonly string[]) => {
    addedCount: number;
    duplicateCount: number;
    limitReached: boolean;
    unfittedLines: string[];
  };
  clearStagedProseGuidance: () => void;
  restoreStagedProseGuidance: (entries: readonly ProseGuidanceEntry[]) => void;
  getMergedProseGuidanceForSend: (
    inlineGuidance: string | null | undefined
  ) => string | null;
  getAppliedProseHintsForSend?: () => AppliedProseHintRecord[];
}

export function useTurnSubmission({
  bundle = null,
  blockedKnockTargets,
  isBusy,
  nextTurnRouteOverride,
  setNextTurnRouteOverride,
  releaseStickyRoutePending,
  setReleaseStickyRoutePending,
  onSendTurn,
  editingTurn,
  setEditingTurn,
  stashedDraftRef,
  inputText,
  setInputText,
  inputTextRef,
  activeSlash,
  setActiveSlash,
  activeSlashRef,
  stagedChoices,
  setStagedChoices,
  stagedChoicesRef,
  setActiveChoiceCharId,
  totalStagedOptionsCount,
  diceMode,
  setDiceMode,
  diceOverride,
  setDiceOverride,
  customDirectiveText,
  setCustomDirectiveText,
  setActivePopover,
  setActiveTray,
  setSlashCursorPos,
  setSubmitSlashError,
  setSlashPickerDismissed,
  setMentionPickerOpen,
  setMentionQuery,
  setMentionSelectedIndex,
  searchCooldownRemaining,
  effectiveRawInput,
  cleanEffectiveRawInput,
  slashAvailabilityContext,
  decomposedInput,
  partyCommandState,
  presentCharacters,
  coLocatedPartyNpcs,
  travelContext,
  worldTimestamp = null,
  resetMagicWand,
  openGmTalk,
  stagedProseGuidanceRef,
  stageInlineProseGuidance,
  clearStagedProseGuidance,
  restoreStagedProseGuidance,
  getMergedProseGuidanceForSend,
  getAppliedProseHintsForSend,
}: UseTurnSubmissionParams) {
  const [fastMoveEnabled, setFastMoveEnabled] = useState<boolean>(() =>
    loadFastMoveExitsPreference()
  );
  const toggleFastMove = () => {
    setFastMoveEnabled((prev) => {
      const next = !prev;
      saveFastMoveExitsPreference(next);
      return next;
    });
  };
  const hasQuickExitBypass = hasFastMoveClientBypass({
    cleanDraftText: cleanEffectiveRawInput,
    mergedProseGuidance: getMergedProseGuidanceForSend(
      decomposedInput.prose_guidance
    ),
    diceMode,
    stagedChoicesCount: totalStagedOptionsCount,
    whispersCount: decomposedInput.whispers.length,
    hasActiveSlash: activeSlash !== null,
  });

  const eligibleFastMoveEdgeIds = useMemo<ReadonlySet<string>>(() => {
    const ids = new Set<string>();
    if (!bundle || !fastMoveEnabled || hasQuickExitBypass) return ids;
    for (const nb of bundle.neighbor_locations ?? []) {
      if (
        isExitFastTravelCueEligible({
          nb,
          bundle,
          coLocatedPartyNpcIds: coLocatedPartyNpcs,
          fastMoveEnabled,
          hasClientBypass: hasQuickExitBypass,
        })
      ) {
        ids.add(nb.edge_id);
      }
    }
    return ids;
  }, [bundle, coLocatedPartyNpcs, fastMoveEnabled, hasQuickExitBypass]);

  const travelReachability = travelContext?.reachability ?? null;
  const travelUnavailableReason = travelContext?.unavailableReason ?? null;
  const travelWorld = travelContext?.world ?? null;

  const handleTravelToLocation = (
    targetLocationId: string,
    travelOpts?: { clearSlashInput?: boolean }
  ) => {
    if (isBusy) return;
    const route = travelReachability?.routesByLocationId.get(targetLocationId);
    const destName =
      route?.locationName ||
      bundle?.visible_locations.find((l) => l.id === targetLocationId)?.name ||
      travelWorld?.locations.find((l) => l.id === targetLocationId)?.name ||
      "destination";
    const prefix = coLocatedPartyNpcs.length > 0 ? "We" : "I";
    setActivePopover("none");
    setMentionPickerOpen(false);
    setSlashPickerDismissed(false);
    if (
      travelOpts?.clearSlashInput ||
      activeSlashRef.current?.command === "travel"
    ) {
      setActiveSlash(null);
      setInputText("");
      setSlashCursorPos(0);
    }
    setSubmitSlashError(null);
    resetMagicWand();
    void onSendTurn({
      userMessage: `${prefix} head toward ${destName}.`,
      fastTravelTargetLocationId: targetLocationId,
      diceMode: "disabled",
    });
  };

  const fastMove: FastMoveComposerProps = {
    enabled: fastMoveEnabled,
    onToggle: toggleFastMove,
    eligibleEdgeIds: eligibleFastMoveEdgeIds,
    travelToDisabled: Boolean(
      travelUnavailableReason ||
        !travelReachability ||
        travelReachability.destinations.length === 0
    ),
    travelToDisabledReason:
      travelUnavailableReason ??
      (travelReachability && travelReachability.destinations.length === 0
        ? "No reachable fast-travel destinations"
        : null),
    travelReachability,
    travelBundle: bundle,
    travelWorld,
    coLocatedPartyNpcIds: coLocatedPartyNpcs,
    onTravelToLocation: handleTravelToLocation,
  };

  const buildGuidanceFields = (inlineGuidance: string | null | undefined) => {
    const effectiveGuidance = getMergedProseGuidanceForSend(inlineGuidance);
    const appliedHints =
      effectiveGuidance && getAppliedProseHintsForSend
        ? getAppliedProseHintsForSend()
        : [];
    return {
      ...(effectiveGuidance ? { proseGuidance: effectiveGuidance } : {}),
      ...(appliedHints.length > 0 ? { appliedProseHints: appliedHints } : {}),
    };
  };

  const sendTurnWithRouting = (opts: CampaignTurnSendOptions) => {
    const routeOverrideRuleId =
      opts.routeOverrideRuleId ?? nextTurnRouteOverride ?? undefined;
    const releaseStickyRoute =
      opts.releaseStickyRoute ?? (releaseStickyRoutePending || undefined);
    setNextTurnRouteOverride(null);
    setReleaseStickyRoutePending(false);
    return onSendTurn({
      ...opts,
      ...(routeOverrideRuleId ? { routeOverrideRuleId } : {}),
      ...(releaseStickyRoute ? { releaseStickyRoute: true } : {}),
    });
  };

  const resetSlashUiFields = (clearPopover = false) => {
    setActiveSlash(null);
    setInputText("");
    setSlashCursorPos(0);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    if (clearPopover) {
      setMentionPickerOpen(false);
      setActivePopover("none");
    }
    resetMagicWand();
  };

  const handleInvokeNarrator = (
    mode: NarrativeMode,
    directive?: string,
    durationMinutes?: number,
    proseGuidance?: string | null,
    targetWorldTimestamp?: string | null
  ) => {
    setActivePopover("none");
    setActiveTray("none");

    if (mode === "custom") {
      setActiveTray("custom_directive");
      return;
    }

    const guidanceFields = buildGuidanceFields(proseGuidance);
    clearStagedProseGuidance();

    if (mode === "describe") {
      resetMagicWand();
      sendTurnWithRouting({
        userMessage: "[Describe the current scene]",
        diceMode: "disabled",
        narrativeMode: "describe",
        ...guidanceFields,
      });
    } else if (mode === "advance") {
      resetMagicWand();
      const userMessage = formatWaitUserMessage({
        durationMinutes,
        targetWorldTimestamp,
        directive,
        currentWorldTimestamp: worldTimestamp,
      });
      sendTurnWithRouting({
        userMessage,
        diceMode: "disabled",
        narrativeMode: "advance",
        narratorDirective: targetWorldTimestamp
          ? undefined
          : directive || undefined,
        durationMinutes: targetWorldTimestamp ? null : (durationMinutes ?? null),
        targetWorldTimestamp: targetWorldTimestamp ?? null,
        ...guidanceFields,
      });
    } else if (mode === "complication") {
      resetMagicWand();
      sendTurnWithRouting({
        userMessage: directive
          ? `[Introduce a complication: ${directive}]`
          : "[Introduce an unexpected complication or external event]",
        diceMode: "disabled",
        narrativeMode: "complication",
        narratorDirective: directive || "An unexpected complication occurs",
        ...guidanceFields,
      });
    }
  };

  const handleInvokeSearch = (focus?: string, proseGuidance?: string | null) => {
    if (isBusy || Boolean(editingTurn) || searchCooldownRemaining > 0) return;
    let parsedDice: number | null = null;
    if (diceMode === "forced" && diceOverride.trim() !== "") {
      const val = parseInt(diceOverride.trim(), 10);
      if (isNaN(val) || val < 1 || val > 20) {
        return;
      }
      parsedDice = val;
    }
    const cleanFocus = focus?.trim() || "";
    const guidanceFields = buildGuidanceFields(proseGuidance);
    clearStagedProseGuidance();
    setActivePopover("none");
    setActiveTray("none");
    setMentionPickerOpen(false);
    setDiceMode("auto");
    setDiceOverride("");
    resetSlashUiFields(false);
    sendTurnWithRouting({
      userMessage: cleanFocus ? `/search ${cleanFocus}` : "/search",
      diceMode,
      manualDiceOverride: diceMode === "forced" ? parsedDice : null,
      searchAction: true,
      searchFocus: cleanFocus || null,
      ...guidanceFields,
    });
  };

  const handleQuickExit = (nb: NeighborLocationView) => {
    if (isBusy) return;
    const inlineGuidance = extractClientNarratorGuidance(
      inputTextRef.current
    ).proseGuidance;
    const guidanceFields = buildGuidanceFields(inlineGuidance);
    const canFastTravel =
      fastMoveEnabled &&
      !hasQuickExitBypass &&
      (bundle ? eligibleFastMoveEdgeIds.has(nb.edge_id) : true);
    clearStagedProseGuidance();
    setActivePopover("none");
    setActiveTray("none");
    setStagedChoices({});
    resetSlashUiFields(false);

    const forcedVal =
      diceMode === "forced" && diceOverride.trim() !== ""
        ? parseInt(diceOverride.trim(), 10)
        : null;

    sendTurnWithRouting({
      userMessage: formatQuickExitMessage(nb, coLocatedPartyNpcs.length > 0),
      diceMode:
        diceMode === "forced"
          ? "forced"
          : nb.is_blocked || (nb.obstacles?.length ?? 0) > 0
            ? "auto"
            : "disabled",
      manualDiceOverride:
        diceMode === "forced" && forcedVal && !isNaN(forcedVal)
          ? forcedVal
          : null,
      ...(canFastTravel ? { fastTravelEdgeId: nb.edge_id } : {}),
      ...guidanceFields,
    });
  };

  const handleSendCustomDirective = () => {
    const trimmed = customDirectiveText.trim();
    if (!trimmed || isBusy) return;
    const guidanceFields = buildGuidanceFields(null);
    clearStagedProseGuidance();
    resetMagicWand();
    sendTurnWithRouting({
      userMessage: trimmed,
      diceMode: "disabled",
      narrativeMode: "custom",
      narratorDirective: trimmed,
      ...guidanceFields,
    });
    setCustomDirectiveText("");
    setActiveTray("none");
  };

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    const raw = effectiveRawInput.trim();
    if ((!raw && totalStagedOptionsCount === 0) || isBusy) return;

    const extracted = extractClientNarratorGuidance(effectiveRawInput);
    const cleanRaw = extracted.cleanText.trim();
    const proseGuidance = extracted.proseGuidance;

    if (
      extracted.narratorLines.length > 0 &&
      !cleanRaw &&
      decomposedInput.whispers.length === 0 &&
      totalStagedOptionsCount === 0 &&
      activeSlash === null
    ) {
      if (proseGuidance) {
        const stageRes = stageInlineProseGuidance(proseGuidance.split("\n"));
        if (!stageRes.limitReached) {
          setMentionQuery("");
          setMentionSelectedIndex(0);
          resetSlashUiFields(true);
        } else if (stageRes.addedCount > 0 && stageRes.unfittedLines.length > 0) {
          const remainingText = formatNarratorGuidanceLines(
            stageRes.unfittedLines.join("\n")
          );
          setInputText(remainingText);
          setSlashCursorPos(remainingText.length);
        }
        return;
      }
      setSubmitSlashError(
        "Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn."
      );
      return;
    }

    const submitErr = validateSlashCommandInput(
      cleanEffectiveRawInput,
      activeSlash,
      slashAvailabilityContext,
      { isSubmitting: true }
    );
    if (submitErr) {
      setSubmitSlashError(submitErr);
      return;
    }

    if (partyCommandState.error) return;

    let thresholdTargetLocationId: string | undefined;
    let overrideUserMessage: string | undefined;

    // Check for slash command shortcuts (excluding /party which submits as a full turn)
    if (cleanRaw.startsWith("/") && !isPartySlashCommand(cleanRaw)) {
      const parts = cleanRaw.slice(1).split(/\s+/);
      const cmdSpec = resolveSlashCommandToken(parts[0] || "");
      const arg = parts.slice(1).join(" ").trim();

      if (cmdSpec?.id === "knock") {
        let resolvedTargetId =
          activeSlash?.command === "knock"
            ? (activeSlash.targetLocationId ?? null)
            : null;
        if (!resolvedTargetId && blockedKnockTargets) {
          const match = resolveKnockTargetFromQuery(arg, blockedKnockTargets);
          if (match.kind === "exact") {
            resolvedTargetId = match.target.locationId;
          }
        }
        if (!resolvedTargetId) {
          setSubmitSlashError("Choose a locked adjacent door.");
          return;
        }
        thresholdTargetLocationId = resolvedTargetId;
        if (
          activeSlash?.command === "knock" &&
          activeSlash.targetLocationId
        ) {
          overrideUserMessage = arg ? `/knock ${arg}` : "/knock";
        } else if (blockedKnockTargets) {
          const match = resolveKnockTargetFromQuery(arg, blockedKnockTargets);
          if (match.kind === "exact") {
            overrideUserMessage = match.remainingMessage
              ? `/knock ${match.remainingMessage}`
              : "/knock";
          }
        }
      } else if (cmdSpec?.id === "travel") {
        let resolvedTargetId =
          activeSlash?.command === "travel"
            ? (activeSlash.targetLocationId ?? null)
            : null;
        if (!resolvedTargetId && travelReachability) {
          const match = resolveTravelTargetFromQuery(
            arg,
            travelReachability.destinations
          );
          if (match.kind === "resolved") {
            resolvedTargetId = match.dest.locationId;
          }
        }
        if (!resolvedTargetId) {
          setSubmitSlashError("Choose a reachable destination.");
          return;
        }
        handleTravelToLocation(resolvedTargetId, { clearSlashInput: true });
        return;
      }
      if (cmdSpec?.id === "gm") {
        resetSlashUiFields(true);
        openGmTalk(arg || null);
        return;
      }
      if (cmdSpec?.id === "help") {
        setActiveTray("slash_help");
        resetSlashUiFields(true);
        return;
      }
      if (cmdSpec?.id === "choice") {
        const parsed = parseChoiceSlashCommand(cleanRaw, presentCharacters);
        if (parsed && parsed.choiceSet.options.length > 0) {
          const targetId = parsed.choiceSet.character_id;
          setStagedChoices((prev) => ({
            ...prev,
            [targetId]: parsed.choiceSet,
          }));
          setActiveChoiceCharId(targetId);
          setActiveTray("choices");
          resetSlashUiFields(false);
          return;
        } else if (parsed && parsed.matchedCharacter) {
          setActiveChoiceCharId(parsed.matchedCharacter.id);
          setActiveTray("choices");
          resetSlashUiFields(false);
          return;
        }
      }
      if (cmdSpec?.id === "look") {
        setDiceMode("auto");
        setDiceOverride("");
        resetSlashUiFields(false);
        handleInvokeNarrator("describe", undefined, undefined, proseGuidance);
        return;
      }
      if (cmdSpec?.id === "search") {
        handleInvokeSearch(arg || undefined, proseGuidance);
        return;
      }
      if (cmdSpec?.id === "wait") {
        setDiceMode("auto");
        setDiceOverride("");
        resetSlashUiFields(false);
        handleInvokeNarrator(
          "advance",
          arg || "a few moments",
          undefined,
          proseGuidance
        );
        return;
      }
      if (cmdSpec?.id === "event") {
        setDiceMode("auto");
        setDiceOverride("");
        resetSlashUiFields(false);
        handleInvokeNarrator(
          "complication",
          arg || undefined,
          undefined,
          proseGuidance
        );
        return;
      }
      if (cmdSpec?.id === "narrate") {
        setDiceMode("auto");
        setDiceOverride("");
        resetSlashUiFields(false);
        if (arg) {
          const targetParentId = editingTurn
            ? editingTurn.parent_turn_id
            : undefined;
          const guidanceFields = buildGuidanceFields(proseGuidance);
          clearStagedProseGuidance();
          sendTurnWithRouting({
            userMessage: arg,
            parentTurnId: targetParentId,
            diceMode: "disabled",
            narrativeMode: "custom",
            narratorDirective: arg,
            ...guidanceFields,
          });
          stashedDraftRef.current = null;
          setEditingTurn(null);
        } else {
          if (proseGuidance) {
            stageInlineProseGuidance(proseGuidance.split("\n"));
          }
          setActiveTray("custom_directive");
        }
        return;
      }
    }

    let parsedDice: number | null = null;
    if (diceMode === "forced" && diceOverride.trim() !== "") {
      const val = parseInt(diceOverride.trim(), 10);
      if (isNaN(val) || val < 1 || val > 20) {
        return;
      }
      parsedDice = val;
    }

    const effectiveChoices =
      totalStagedOptionsCount > 0
        ? cleanStagedChoicesForSend(stagedChoices)
        : undefined;

    const isEditMode = Boolean(editingTurn && editingTurn.parent_turn_id);
    const targetParentId = isEditMode ? editingTurn!.parent_turn_id : undefined;

    const narratorOpts =
      isEditMode && editingTurn
        ? inferNarratorTurnOptions(editingTurn, cleanRaw)
        : { isNarrator: false };

    const draftSnapshot = {
      inputText,
      activeSlash,
      diceMode,
      diceOverride,
      stagedChoices,
      stagedProseGuidance: cloneProseGuidanceEntries(
        stagedProseGuidanceRef.current
      ),
    };

    const restoreDraftIfEmpty = () => {
      if (
        !inputTextRef.current.trim() &&
        activeSlashRef.current === null &&
        Object.keys(stagedChoicesRef.current).length === 0 &&
        stagedProseGuidanceRef.current.length === 0
      ) {
        setActiveSlash(draftSnapshot.activeSlash);
        setInputText(draftSnapshot.inputText);
        setSlashCursorPos(draftSnapshot.inputText.length);
        setDiceMode(draftSnapshot.diceMode);
        setDiceOverride(draftSnapshot.diceOverride);
        setStagedChoices(draftSnapshot.stagedChoices);
        restoreStagedProseGuidance(draftSnapshot.stagedProseGuidance);
      }
    };

    const guidanceFields = buildGuidanceFields(proseGuidance);

    const effectiveThresholdTargetId =
      thresholdTargetLocationId ??
      (isEditMode &&
      !cleanRaw.startsWith("/") &&
      editingTurn?.pre_turn?.threshold_contact_mode === "knock"
        ? (editingTurn.pre_turn.threshold_target_location_id ?? undefined)
        : undefined);

    const sendPromise = narratorOpts.isNarrator
      ? sendTurnWithRouting({
          userMessage: cleanRaw,
          parentTurnId: targetParentId,
          diceMode: "disabled",
          narrativeMode: narratorOpts.narrativeMode,
          narratorDirective: narratorOpts.narratorDirective || cleanRaw,
          durationMinutes: narratorOpts.durationMinutes,
          ...guidanceFields,
        })
      : sendTurnWithRouting({
          userMessage: overrideUserMessage ?? cleanRaw,
          parentTurnId: targetParentId,
          diceMode,
          manualDiceOverride: diceMode === "forced" ? parsedDice : null,
          characterChoices: effectiveChoices,
          partyAction:
            partyCommandState.action ??
            (isEditMode ? editingTurn?.pre_turn?.party_action ?? null : null),
          ...(effectiveThresholdTargetId
            ? { thresholdTargetLocationId: effectiveThresholdTargetId }
            : {}),
          ...guidanceFields,
        });

    void Promise.resolve(sendPromise).then((outcome) => {
      if (outcome === "aborted" || outcome === "failed_pre_save") {
        restoreDraftIfEmpty();
      }
    });

    stashedDraftRef.current = null;
    setEditingTurn(null);
    setDiceMode("auto");
    setDiceOverride("");
    setStagedChoices({});
    clearStagedProseGuidance();
    setActiveTray("none");
    setMentionQuery("");
    setMentionSelectedIndex(0);
    resetSlashUiFields(true);
  };

  return {
    fastMove,
    sendTurnWithRouting,
    handleInvokeNarrator,
    handleInvokeSearch,
    handleQuickExit,
    handleTravelToLocation,
    handleSendCustomDirective,
    handleSend,
  };
}
