import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActiveSlashCommand, ComposerPopoverId, ComposerTrayId, DiceMode, TurnNodeRecord,
} from "../types";
import { useGmTalk } from "../hooks/useGmTalk";
import { useMagicWand } from "../hooks/useMagicWand";
import {
  extractClientNarratorGuidance,
  formatNarratorGuidanceLines,
  stripNarratorGuidanceLines,
} from "../utils/mentions";
import { resolveActivePovDisplayName } from "../utils/actorIdentity";
import { getTurnTreeNodes } from "../utils/turnTree";
import { getLatestBranchTurnId } from "./chat/arrivalHelpers";
import { type ChatStageProps } from "./chat/chatHelpers";
import { ChatComposer } from "./chat/ChatComposer";
import {
  ContextHealthModal,
  type ContextHealthTab,
} from "./chat/ContextHealthModal";
import { getActiveTurnForTelemetry } from "./chat/contextHealthHelpers";
import { useChatStageEffects } from "./chat/hooks/useChatStageEffects";
import { useChatTurnInspection } from "./chat/hooks/useLazyTurnInspection";
import { useComposerSlashAndMentions } from "./chat/hooks/useComposerSlashAndMentions";
import { useDirectorChoicesState } from "./chat/hooks/useDirectorChoicesState";
import { useProseGuidanceState } from "./chat/hooks/useProseGuidanceState";
import { useProseEditActions } from "./chat/hooks/useProseEditActions";
import { useProseVarietyAutoState } from "./chat/hooks/useProseVarietyAutoState";
import { useTurnEditAndActions } from "./chat/hooks/useTurnEditAndActions";
import { useTurnSubmission } from "./chat/hooks/useTurnSubmission";
import { useViewpointSwitchState } from "./chat/hooks/useViewpointSwitchState";
import { isNonPrimaryRoutingDecision } from "./chat/routingHelpers";
import { ChatStageHeader } from "./chat/stage/ChatStageHeader";
import { ChatTurnFeed } from "./chat/stage/ChatTurnFeed";
import {
  buildAllCampaignCharacters, buildPresentCharacters, computeTurnTreeMeta,
  formatCollapsedPresenceLabel, type StashedComposerDraft,
} from "./chat/stage/chatStageHelpers";
import {
  ActiveAgentModalTarget,
  AgentChangesModal,
} from "./inspector/AgentChangesModal";
import { ThemePaneBackdrop } from "./shared/ThemePaneBackdrop";

export const ChatStage: React.FC<ChatStageProps> = ({
  bundle,
  world = null,
  character,
  pendingLocationOverrideId,
  isStreaming,
  isPhase4Running = false,
  phase3Progress = null,
  phase4ProgressByTurn = {},
  liveStream,
  streamError,
  onDismissStreamError,
  onStopTurn,
  onOpenSettings,
  onRetryPhase5,
  onSendTurn,
  onCheckoutTurn,
  onDeleteLastTurn,
  scrollTargetTurn = null,
  focusComposerNonce = 0,
  onOpenStoryTimelines,
  showSidebarToggle = false,
  isSidebarOpen = false,
  onToggleSidebar,
  isInspectorOpen = true,
  onToggleInspector,
  hasInspectorAttention = false,
  isMobileLayout = false,
  onUpdateTurnBookmark,
  onSummarizeTurnForBookmark,
  onCampaignBundleChange,
  onOpenCodex,
  onOpenPartyModal,
  onOpenMechanicsHelp,
  onOpenChapterInStory,
  onRequestCloseChapter,
  dirtyChapterId = null,
  pendingGmChapterLaunch = null,
  onConsumeGmChapterLaunch,
  onChapterUpdated,
  lazyTurns,
  contextHealthRequest = null,
  memoryConfig,
  actorProfile = null,
  routingConfig = null,
  onUpdateCampaignRoutingMode,
  onPatchCampaignWorldSettings,
  onEditingTurnChange,
}) => {
  const isBusy = isStreaming || isPhase4Running;
  const [nextTurnRouteOverride, setNextTurnRouteOverride] = useState<string | null>(null);
  const [releaseStickyRoutePending, setReleaseStickyRoutePending] = useState(false);

  const activeLeafTurn = useMemo(
    () =>
      bundle.active_branch_turns.find(
        (t) => t.id === bundle.campaign.active_leaf_turn_id
      ) ??
      bundle.active_branch_turns[bundle.active_branch_turns.length - 1] ??
      null,
    [bundle.active_branch_turns, bundle.campaign.active_leaf_turn_id]
  );

  const activeStickyRouting =
    !releaseStickyRoutePending &&
    activeLeafTurn?.routing &&
    isNonPrimaryRoutingDecision(activeLeafTurn.routing) &&
    activeLeafTurn.routing.sticky_cooldown_remaining > 0
      ? activeLeafTurn.routing
      : null;

  const [inputText, setInputText] = useState("");
  const [activeSlash, setActiveSlash] = useState<ActiveSlashCommand | null>(null);
  const [slashPickerDismissed, setSlashPickerDismissed] = useState(false);
  const [slashSelectedIndex, setSlashSelectedIndex] = useState(0);
  const [slashCursorPos, setSlashCursorPos] = useState(0);
  const [submitSlashError, setSubmitSlashError] = useState<string | null>(null);
  const [diceMode, setDiceMode] = useState<DiceMode>("auto");
  const [diceOverride, setDiceOverride] = useState<string>("");
  const [editingTurn, setEditingTurn] = useState<TurnNodeRecord | null>(null);
  useEffect(() => {
    onEditingTurnChange?.(Boolean(editingTurn));
    return () => onEditingTurnChange?.(false);
  }, [editingTurn, onEditingTurnChange]);
  const stashedDraftRef = useRef<StashedComposerDraft | null>(null);
  const inputTextRef = useRef(inputText);
  inputTextRef.current = inputText;
  const activeSlashRef = useRef(activeSlash);
  activeSlashRef.current = activeSlash;
  const handleCancelEditRef = useRef<() => void>(() => {});
  const [customDirectiveText, setCustomDirectiveText] = useState("");
  const [activeAgentModal, setActiveAgentModal] = useState<ActiveAgentModalTarget | null>(null);
  const [isContextHealthOpen, setIsContextHealthOpen] = useState(false);
  const [contextHealthInitialTab, setContextHealthInitialTab] =
    useState<ContextHealthTab>("telemetry");
  const [openTurnPopover, setOpenTurnPopover] = useState<{
    turnId: string;
    kind: "model" | "swipe";
  } | null>(null);
  const [inspectedTelemetryTurnId, setInspectedTelemetryTurnId] = useState<string | null>(null);
  const [highlightedTurnId, setHighlightedTurnId] = useState<string | null>(null);
  const [localExpandedChapterIds, setLocalExpandedChapterIds] = useState<
    Record<string, boolean>
  >({});
  const expandedChapterIds =
    lazyTurns?.expandedChapterIds ?? localExpandedChapterIds;
  const setExpandedChapterIds = setLocalExpandedChapterIds;
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const [activePopover, setActivePopover] = useState<ComposerPopoverId>("none");
  const [activeTray, setActiveTray] = useState<ComposerTrayId>("none");

  const turnFeedRef = useRef<HTMLDivElement | null>(null);
  const gmDrawerRef = useRef<HTMLElement | null>(null);
  const composerBarRef = useRef<HTMLFormElement | null>(null);
  const narratorBtnRef = useRef<HTMLButtonElement | null>(null);
  const exitsBtnRef = useRef<HTMLButtonElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const activeTelemetryTurn = useMemo(() => getActiveTurnForTelemetry(bundle), [bundle]);
  const activeTurnTelemetry = activeTelemetryTurn?.telemetry ?? null;

  const lastBranchTurn =
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1];
  const lastTurnId =
    getLatestBranchTurnId(bundle.active_branch_turns) ??
    bundle.campaign.active_leaf_turn_id ??
    undefined;
  const activeTurnDepth = lastBranchTurn?.depth_index ?? 0;

  const presentCharacters = useMemo(
    () =>
      buildPresentCharacters(
        bundle.present_character_ids,
        bundle.character_records,
        character
      ),
    [bundle.present_character_ids, bundle.character_records, character]
  );

  const allCampaignCharacters = useMemo(
    () => buildAllCampaignCharacters(bundle.character_records, character, bundle.campaign),
    [bundle.character_records, character, bundle.campaign]
  );

  const presentCharacterIds = useMemo(
    () => presentCharacters.map((c) => c.id),
    [presentCharacters]
  );

  const gmUnlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const gmTalk = useGmTalk({
    campaignId: bundle.campaign.id, activeLeafTurnId: bundle.campaign.active_leaf_turn_id ?? null,
    unlockLore: gmUnlockLore, isCampaignStreaming: isBusy, textareaRef, dirtyChapterId,
    onCampaignBundleChange, onChapterUpdated,
  });
  const povSwitch = useViewpointSwitchState({
    campaignId: bundle.campaign.id, activeLeafTurnId: bundle.campaign.active_leaf_turn_id ?? null,
    bundle, onCampaignBundleChange,
  });
  const activePovDisplayName = resolveActivePovDisplayName(bundle, "");

  const effectiveWandParentId = editingTurn
    ? (editingTurn.parent_turn_id ?? null)
    : (lastBranchTurn?.id ?? null);
  const wandContextKey = `${bundle.campaign.id}:${effectiveWandParentId ?? "root"}:${
    pendingLocationOverrideId ?? bundle.active_location.id
  }:${editingTurn ? `edit-${editingTurn.id}` : "new"}`;

  const strippedWandText = stripNarratorGuidanceLines(inputText);
  const magicWand = useMagicWand({
    fieldRole: "player_turn_prompt",
    value: strippedWandText,
    onChange: (enrichedText) => {
      const { narratorLines } = extractClientNarratorGuidance(inputTextRef.current);
      if (narratorLines.length === 0) {
        setInputText(enrichedText);
        return;
      }
      const joinedGuidance = narratorLines.join("\n");
      const trimmedEnriched = enrichedText.trimEnd();
      setInputText(
        trimmedEnriched ? `${trimmedEnriched}\n${joinedGuidance}` : joinedGuidance
      );
    },
    contextRef: {
      scope: "campaign_turn",
      campaign_id: bundle.campaign.id,
      parent_turn_id: effectiveWandParentId,
      override_location_id: pendingLocationOverrideId ?? null,
    },
    contextKey: wandContextKey,
    disabled: isBusy || Boolean(activeSlash) || !strippedWandText.trim(),
    maxWords: 120,
  });

  const choicesState = useDirectorChoicesState({
    initialCharId: character?.id ?? "",
    presentCharacters,
    activeTray,
    setActiveTray,
    diceMode,
    setDiceMode,
    diceOverride,
  });

  const proseVarietyAuto = useProseVarietyAutoState({
    bundle,
    onPatchCampaignWorldSettings,
  });
  const proseEditActions = useProseEditActions({
    bundle,
    onCampaignBundleChange,
    onCancelPromptEdit: () => handleCancelEditRef.current(),
    bumpDiagnosticsRefreshNonce: proseVarietyAuto.bumpDiagnosticsRefreshNonce,
  });

  const handleOpenProseVarietyModal = () => {
    setInspectedTelemetryTurnId(null);
    setContextHealthInitialTab("prose_variety");
    setIsContextHealthOpen(true);
  };

  const handleOpenContextHealthTurn = useCallback(
    (tid: string, tab: ContextHealthTab = "telemetry") => {
      setInspectedTelemetryTurnId(tid);
      setContextHealthInitialTab(tab);
      setIsContextHealthOpen(true);
    },
    []
  );

  const proseGuidanceState = useProseGuidanceState({
    activeTray,
    setActiveTray,
    inputTextRef,
    textareaRef,
    autoEntries: editingTurn ? [] : proseVarietyAuto.autoEntries,
    autoModeEnabled: proseVarietyAuto.autoModeEnabled,
    autoModePausedForEdit: Boolean(editingTurn && proseVarietyAuto.autoModeEnabled),
    onToggleAutoMode: (enabled) => {
      void proseVarietyAuto.toggleAutoMode(enabled);
    },
    onOpenProseVariety: handleOpenProseVarietyModal,
    onSnoozeAutoHint: proseVarietyAuto.snoozeAutoHint,
    onSnoozeAutoHints: proseVarietyAuto.snoozeAutoHints,
  });

  const slashMentions = useComposerSlashAndMentions({
    bundle,
    world,
    pendingLocationOverrideId,
    presentCharacters,
    allCampaignCharacters,
    presentCharacterIds,
    editingTurn,
    inputText,
    setInputText,
    activeSlash,
    setActiveSlash,
    slashPickerDismissed,
    setSlashPickerDismissed,
    setSlashSelectedIndex,
    slashCursorPos,
    setSlashCursorPos,
    submitSlashError,
    setSubmitSlashError,
    setActiveTray,
    setActivePopover,
    textareaRef,
    onOpenProseGuidance: proseGuidanceState.openPanelForNewEntry,
  });

  const stageEffects = useChatStageEffects({
    bundle,
    isMobileLayout,
    lastTurnId,
    lastBranchTurn,
    activeAgentModal,
    setActiveAgentModal,
    isContextHealthOpen,
    setIsContextHealthOpen,
    setInspectedTelemetryTurnId,
    setContextHealthInitialTab,
    contextHealthRequest,
    pendingGmChapterLaunch,
    onConsumeGmChapterLaunch,
    gmTalk,
    gmDrawerRef,
    composerBarRef,
    turnFeedRef,
    textareaRef,
    scrollTargetTurn,
    focusComposerNonce,
    ensureTurnLoaded: lazyTurns?.ensureTurnLoaded,
    setExpandedChapterIds,
    setHighlightedTurnId,
    setShowJumpToLatest,
    setNextTurnRouteOverride,
    setReleaseStickyRoutePending,
    setEditingTurn,
    stashedDraftRef,
    handleCancelEditRef,
    setActiveSlash,
    setSlashCursorPos,
    setSubmitSlashError,
    setSlashPickerDismissed,
    setActivePopover,
    setActiveTray,
    setStagedChoices: choicesState.setStagedChoices,
    setOpenTurnPopover,
    resetMagicWand: magicWand.reset,
    clearProseGuidance: proseGuidanceState.clearAll,
  });

  const turnInspection = useChatTurnInspection({
    bundle, loadedChaptersById: lazyTurns?.loadedChaptersById,
    activeAgentTurnId: activeAgentModal?.turnId ?? null, inspectedTelemetryTurnId,
    isContextHealthOpen, openMemoryIds: stageEffects.openMemoryIds,
    toggleMemoriesBase: stageEffects.toggleMemories,
  });
  const modalTelemetryTurn = turnInspection.resolveModalTelemetryTurn(activeTelemetryTurn);

  // Global escape & outside click listener for popovers/drawers
  const { mentionPickerOpen, slashPickerOpen, setMentionPickerOpen } =
    slashMentions;
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (activePopover === "none") return;
      if (
        composerBarRef.current &&
        !composerBarRef.current.contains(e.target as Node)
      ) {
        setActivePopover("none");
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (mentionPickerOpen) {
          setMentionPickerOpen(false);
          return;
        }
        if (slashPickerOpen) {
          setSlashPickerDismissed(true);
          return;
        }
        if (activePopover !== "none") {
          const prev = activePopover;
          setActivePopover("none");
          if (prev === "narrator" && narratorBtnRef.current) {
            narratorBtnRef.current.focus();
          }
          if (prev === "exits" && exitsBtnRef.current) {
            exitsBtnRef.current.focus();
          }
        } else if (activeTray !== "none") {
          const prev = activeTray;
          setActiveTray("none");
          if (prev === "prose_guidance") {
            window.requestAnimationFrame(() => textareaRef.current?.focus());
          }
        } else if (editingTurn) {
          handleCancelEditRef.current();
        }
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [activePopover, activeTray, editingTurn, mentionPickerOpen, slashPickerOpen, setMentionPickerOpen]);

  const turnEditActions = useTurnEditAndActions({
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
    stagedChoices: choicesState.stagedChoices,
    setStagedChoices: choicesState.setStagedChoices,
    setActiveChoiceCharId: choicesState.setActiveChoiceCharId,
    activeTray,
    setActiveTray,
    setSlashCursorPos,
    setSubmitSlashError,
    setSlashPickerDismissed,
    setOpenTurnPopover,
    resetMagicWand: magicWand.reset,
    textareaRef,
    onSendTurn,
    onCheckoutTurn,
    onDeleteLastTurn,
    stagedProseGuidanceRef: proseGuidanceState.stagedEntriesRef,
    hydrateProseGuidance: proseGuidanceState.hydrateFromGuidance,
    restoreProseGuidance: proseGuidanceState.restoreEntries,
    clearProseGuidance: proseGuidanceState.clearAll,
  });

  const turnSubmission = useTurnSubmission({
    bundle,
    blockedKnockTargets: slashMentions.blockedKnockTargets,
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
    stagedChoices: choicesState.stagedChoices,
    setStagedChoices: choicesState.setStagedChoices,
    stagedChoicesRef: choicesState.stagedChoicesRef,
    setActiveChoiceCharId: choicesState.setActiveChoiceCharId,
    totalStagedOptionsCount: choicesState.totalStagedOptionsCount,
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
    setMentionPickerOpen: slashMentions.setMentionPickerOpen,
    setMentionQuery: slashMentions.setMentionQuery,
    setMentionSelectedIndex: slashMentions.setMentionSelectedIndex,
    searchCooldownRemaining: slashMentions.searchCooldownRemaining,
    effectiveRawInput: slashMentions.effectiveRawInput,
    cleanEffectiveRawInput: slashMentions.cleanEffectiveRawInput,
    slashAvailabilityContext: slashMentions.slashAvailabilityContext,
    decomposedInput: slashMentions.decomposedInput,
    partyCommandState: slashMentions.partyCommandState,
    presentCharacters,
    coLocatedPartyNpcs: slashMentions.coLocatedPartyNpcs,
    travelContext: slashMentions.travelContext,
    worldTimestamp: bundle.current_world_snapshot.world_timestamp,
    resetMagicWand: magicWand.reset,
    openGmTalk: gmTalk.open,
    stagedProseGuidanceRef: proseGuidanceState.stagedEntriesRef,
    stageInlineProseGuidance: proseGuidanceState.stageInlineLines,
    clearStagedProseGuidance: proseGuidanceState.clearAll,
    restoreStagedProseGuidance: proseGuidanceState.restoreEntries,
    getMergedProseGuidanceForSend: proseGuidanceState.getMergedForSend,
    getAppliedProseHintsForSend: proseGuidanceState.getAppliedProseHintsForSend,
  });

  const {
    siblingsByParent,
    childCountByParent,
    activeLeafContinuationCount,
  } = useMemo(
    () => computeTurnTreeMeta(getTurnTreeNodes(bundle), lastBranchTurn?.id),
    [bundle, lastBranchTurn?.id]
  );

  const collapsedPresenceLabel = formatCollapsedPresenceLabel(
    presentCharacters.length
  );

  return (
    <main id="main-content" tabIndex={-1} className="chat-stage">
      <ThemePaneBackdrop slot="campaign_chat_bg" />
      <ChatStageHeader
        campaignName={bundle.campaign.name}
        activeLocationName={bundle.active_location.name}
        collapsedPresenceLabel={collapsedPresenceLabel}
        presentCharactersCount={presentCharacters.length}
        activeTurnTelemetry={activeTurnTelemetry}
        onOpenTelemetry={() => {
          setInspectedTelemetryTurnId(null);
          setContextHealthInitialTab("telemetry");
          setIsContextHealthOpen(true);
        }}
        proseVarietySummary={proseVarietyAuto.summary}
        onOpenProseVariety={handleOpenProseVarietyModal}
        showSidebarToggle={showSidebarToggle}
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={onToggleSidebar}
        isInspectorOpen={isInspectorOpen}
        onToggleInspector={onToggleInspector}
        hasInspectorAttention={hasInspectorAttention}
        clockAdvanceFlash={stageEffects.clockAdvanceFlash}
        worldTimestamp={stageEffects.worldTimestamp}
        clockParts={stageEffects.clockParts}
        isBusy={isBusy}
        activeTurnDepth={activeTurnDepth}
        onOpenStoryTimelines={onOpenStoryTimelines}
        activePovName={activePovDisplayName || null}
        isPovDrawerOpen={povSwitch.isOpen}
        isPovSwitchDisabled={isBusy}
        onTogglePovDrawer={() => {
          if (gmTalk.isOpen) gmTalk.minimize();
          povSwitch.toggle();
        }}
      />

      <ChatTurnFeed
        turnFeedRef={turnFeedRef} gmDrawerRef={gmDrawerRef} bundle={bundle} character={character}
        allCampaignCharacters={allCampaignCharacters} presentCharacterIds={presentCharacterIds}
        siblingsByParent={siblingsByParent} childCountByParent={childCountByParent}
        activeLeafContinuationCount={activeLeafContinuationCount} lastBranchTurn={lastBranchTurn}
        lastTurnId={lastTurnId} isBusy={isBusy} isDeletingTurn={turnEditActions.isDeletingTurn}
        isMobileLayout={isMobileLayout} editingTurn={editingTurn} hasDeleteLastHandler={Boolean(onDeleteLastTurn)}
        highlightedTurnId={highlightedTurnId} openCognitionIds={stageEffects.openCognitionIds}
        openMemoryIds={stageEffects.openMemoryIds} arrivalManualOverrides={stageEffects.arrivalManualOverrides}
        expandedChapterIds={expandedChapterIds} setExpandedChapterIds={setExpandedChapterIds}
        lazyTurns={lazyTurns} inspectionDetailsByTurnId={turnInspection.detailsByTurnId}
        inspectionLoadingByTurnId={turnInspection.loadingByTurnId} inspectionErrorsByTurnId={turnInspection.errorsByTurnId}
        onRetryInspectionTurn={turnInspection.loadDetail} phase3Progress={phase3Progress}
        phase4ProgressByTurn={phase4ProgressByTurn} liveStream={liveStream} streamError={streamError}
        routingConfig={routingConfig} openTurnPopover={openTurnPopover} setOpenTurnPopover={setOpenTurnPopover}
        showJumpToLatest={showJumpToLatest} setShowJumpToLatest={setShowJumpToLatest}
        onToggleArrivalCard={stageEffects.handleToggleArrivalCard} onToggleCognition={stageEffects.toggleCognition}
        onToggleMemories={turnInspection.handleToggleMemories} onCheckoutTurn={onCheckoutTurn}
        onBranchFromTurn={turnEditActions.handleBranchFromTurn} onStartEdit={(t) => { proseEditActions.cancelTweak(); turnEditActions.handleStartEdit(t); }}
        onCancelEdit={turnEditActions.handleCancelEdit} onSwipeRegenerate={turnEditActions.handleSwipeRegenerate}
        onRetryWithRoute={turnEditActions.handleRetryWithRoute} onDeleteLast={turnEditActions.handleDeleteLast}
        setActiveAgentModal={setActiveAgentModal} onUpdateTurnBookmark={onUpdateTurnBookmark}
        onSummarizeTurnForBookmark={onSummarizeTurnForBookmark} onOpenContextHealthTurn={handleOpenContextHealthTurn}
        onOpenChapterInStory={onOpenChapterInStory} onRequestCloseChapter={onRequestCloseChapter}
        onOpenStoryTimelines={onOpenStoryTimelines} onSendTurn={onSendTurn} onOpenSettings={onOpenSettings}
        onRetryPhase5={onRetryPhase5} onDismissStreamError={onDismissStreamError}
        gmTalk={gmTalk} povSwitch={povSwitch} gmUnlockLore={gmUnlockLore}
        onOpenCodex={onOpenCodex} onOpenPartyModal={onOpenPartyModal} onOpenMechanicsHelp={onOpenMechanicsHelp}
        proseEdit={proseEditActions.turnFeedProseEdit}
      />

      {/* Quick Action Bar + Composer (Shared between Story Mode and GM Talk Mode) */}
      <ChatComposer
        composerBarRef={composerBarRef}
        narratorBtnRef={narratorBtnRef}
        exitsBtnRef={exitsBtnRef}
        textareaRef={textareaRef}
        character={character}
        editingTurn={editingTurn}
        activeTray={activeTray}
        setActiveTray={setActiveTray}
        activePopover={activePopover}
        setActivePopover={setActivePopover}
        customDirectiveText={customDirectiveText}
        setCustomDirectiveText={setCustomDirectiveText}
        presentCharacters={presentCharacters}
        allCampaignCharacters={allCampaignCharacters}
        presentCharacterIds={presentCharacterIds}
        stagedChoices={choicesState.stagedChoices}
        activeChoiceCharId={choicesState.activeChoiceCharId}
        setActiveChoiceCharId={choicesState.setActiveChoiceCharId}
        activeCharRecord={choicesState.activeCharRecord}
        totalStagedOptionsCount={choicesState.totalStagedOptionsCount}
        diceMode={diceMode}
        setDiceMode={setDiceMode}
        diceOverride={diceOverride}
        setDiceOverride={setDiceOverride}
        hasActiveGates={choicesState.hasActiveGates}
        choicePreview={choicesState.choicePreview}
        choiceSlashWarning={slashMentions.choiceSlashWarning}
        partySlashWarning={slashMentions.partyCommandState.error}
        decomposedInput={slashMentions.decomposedInput}
        mentionPickerOpen={slashMentions.mentionPickerOpen}
        setMentionPickerOpen={slashMentions.setMentionPickerOpen}
        mentionQuery={slashMentions.mentionQuery}
        mentionMode={slashMentions.mentionMode}
        mentionCharacters={slashMentions.mentionPool}
        mentionSelectedIndex={slashMentions.mentionSelectedIndex}
        setMentionSelectedIndex={slashMentions.setMentionSelectedIndex}
        filteredMentionCharacters={slashMentions.filteredMentionCharacters}
        mentionPickerItems={slashMentions.mentionPickerItems}
        onSelectNarrator={slashMentions.handleSelectNarratorMention}
        proseGuidance={proseGuidanceState.composerProseGuidanceProps}
        activeSlash={activeSlash}
        slashPickerOpen={slashMentions.slashPickerOpen}
        slashPickerStage={slashMentions.slashPickerStage}
        slashPickerItems={slashMentions.slashPickerItems}
        slashSelectedIndex={slashSelectedIndex}
        setSlashSelectedIndex={setSlashSelectedIndex}
        slashHardError={slashMentions.slashHardError}
        slashSyntaxHint={slashMentions.slashSyntaxHint}
        slashAvailabilityContext={slashMentions.slashAvailabilityContext}
        onSelectSlashItem={slashMentions.handleSelectSlashItem}
        onDismissSlashPicker={() => setSlashPickerDismissed(true)}
        onClearActiveSlash={slashMentions.handleClearActiveSlash}
        onBackspaceSlashPill={slashMentions.handleBackspaceSlashPill}
        onInsertSlashFromHelp={slashMentions.handleInsertSlashFromHelp}
        onComposerInputChange={slashMentions.handleComposerInputChange}
        onComposerCursorChange={slashMentions.handleComposerCursorChange}
        inputText={inputText}
        setInputText={setInputText}
        isBusy={isBusy}
        isStreaming={isStreaming}
        isPhase4Running={isPhase4Running}
        onStopTurn={onStopTurn}
        magicWand={magicWand}
        activeLocationName={bundle.active_location.name}
        worldTimestamp={bundle.current_world_snapshot.world_timestamp}
        neighborLocations={bundle.neighbor_locations}
        handleSelectMention={slashMentions.handleSelectMention}
        handleRemoveMentionChip={slashMentions.handleRemoveMentionChip}
        checkAndTriggerMention={slashMentions.checkAndTriggerMention}
        handleInvokeNarrator={turnSubmission.handleInvokeNarrator}
        handleInvokeSearch={turnSubmission.handleInvokeSearch}
        searchCooldownRemaining={slashMentions.searchCooldownRemaining}
        isGmMode={slashMentions.unlockLore}
        handleQuickExit={turnSubmission.handleQuickExit}
        fastMove={turnSubmission.fastMove}
        handleSendCustomDirective={turnSubmission.handleSendCustomDirective}
        handleClearAllChoices={choicesState.handleClearAllChoices}
        handleClearCharChoices={choicesState.handleClearCharChoices}
        handleSetDC={choicesState.handleSetDC}
        handleAddOption={choicesState.handleAddOption}
        handleUpdateOption={choicesState.handleUpdateOption}
        handleRemoveOption={choicesState.handleRemoveOption}
        handleCancelEdit={turnEditActions.handleCancelEdit}
        handleSend={turnSubmission.handleSend}
        onOpenGmTalk={() => {
          if (povSwitch.isOpen) povSwitch.close();
          gmTalk.open();
        }}
        onOpenMechanicsHelp={onOpenMechanicsHelp}
        routingConfig={routingConfig}
        campaignRoutingMode={bundle.campaign.world_settings?.routing_mode ?? "auto"}
        pinnedRoutingRuleId={bundle.campaign.world_settings?.pinned_routing_rule_id ?? null}
        activeStickyRouting={activeStickyRouting}
        releaseStickyPending={releaseStickyRoutePending}
        nextTurnRouteOverride={nextTurnRouteOverride}
        onNextTurnRouteOverrideChange={setNextTurnRouteOverride}
        onChangeCampaignRoutingMode={onUpdateCampaignRoutingMode}
        onReleaseStickyRoute={() => setReleaseStickyRoutePending(true)}
        onUndoReleaseStickyRoute={() => setReleaseStickyRoutePending(false)}
        gmMode={{
          isActive: gmTalk.isModeActive,
          isStreaming: gmTalk.isStreaming,
          isCampaignStreaming: isBusy,
          draftText: gmTalk.draftText,
          pinnedMentions: gmTalk.pinnedMentions,
          mentionTrigger: gmTalk.mentionTrigger,
          mentionPopoverOpen: gmTalk.mentionPopoverOpen,
          mentionItems: gmTalk.mentionItems,
          mentionLoading: gmTalk.mentionLoading,
          mentionSelectedIndex: gmTalk.mentionSelectedIndex,
          onHoverMentionIndex: gmTalk.setMentionSelectedIndex,
          onDraftChange: gmTalk.handleDraftChange,
          onDraftCursorChange: gmTalk.handleDraftCursorChange,
          onSelectMentionCategory: gmTalk.handleSelectCategory,
          onSelectMentionCandidate: gmTalk.handleSelectCandidate,
          onPopCategoryToBrowse: gmTalk.handlePopCategoryToBrowse,
          onDismissMentionPopover: gmTalk.dismissMentionPopover,
          onRemovePinnedMention: gmTalk.handleRemovePinnedMention,
          onInsertAtTrigger: gmTalk.insertAtTrigger,
          onSend: () => {
            void gmTalk.sendMessage();
          },
          onStop: gmTalk.stopStreaming,
          onToggleOpen: () => {
            if (povSwitch.isOpen) povSwitch.close();
            gmTalk.toggle();
          },
          onMinimize: gmTalk.minimize,
        }}
      />

      {/* Phase 4 Clerk & Character Agent Changes Modal */}
      {activeAgentModal && (
        <AgentChangesModal
          target={activeAgentModal}
          bundle={bundle}
          loadedChaptersById={lazyTurns?.loadedChaptersById}
          turnDetail={turnInspection.detailsByTurnId[activeAgentModal.turnId] ?? null}
          isLoadingDetail={Boolean(turnInspection.loadingByTurnId[activeAgentModal.turnId])}
          detailError={turnInspection.errorsByTurnId[activeAgentModal.turnId] ?? null}
          onRetryDetail={() => void turnInspection.loadDetail(activeAgentModal.turnId)}
          turnProgress={phase4ProgressByTurn[activeAgentModal.turnId]}
          onClose={() => setActiveAgentModal(null)}
        />
      )}

      {/* Turn Context Telemetry & Context Health Modal */}
      <ContextHealthModal
        isOpen={isContextHealthOpen}
        onClose={() => {
          setIsContextHealthOpen(false);
          setInspectedTelemetryTurnId(null);
          setContextHealthInitialTab("telemetry");
        }}
        telemetry={modalTelemetryTurn?.telemetry ?? null}
        turnDepth={modalTelemetryTurn?.depth_index ?? null}
        bundle={bundle}
        world={world ?? null}
        characters={allCampaignCharacters}
        inspectedTurn={modalTelemetryTurn ?? null}
        isLoadingInspectedTurn={Boolean(inspectedTelemetryTurnId && turnInspection.loadingByTurnId[inspectedTelemetryTurnId])}
        inspectedTurnError={inspectedTelemetryTurnId ? (turnInspection.errorsByTurnId[inspectedTelemetryTurnId] ?? null) : null}
        onRetryInspectedTurn={inspectedTelemetryTurnId ? () => void turnInspection.loadDetail(inspectedTelemetryTurnId) : undefined}
        memoryConfig={memoryConfig}
        routingConfig={routingConfig}
        initialTab={contextHealthInitialTab}
        onOpenSettings={onOpenSettings}
        onOpenMechanicsHelp={onOpenMechanicsHelp}
        composerInputText={
          proseGuidanceState.joinedGuidance
            ? inputText
              ? `${inputText}\n${formatNarratorGuidanceLines(proseGuidanceState.joinedGuidance)}`
              : formatNarratorGuidanceLines(proseGuidanceState.joinedGuidance)
            : inputText
        }
        onInsertNarratorHint={proseGuidanceState.insertDiagnosticHint}
        onApplyTopNarratorHints={proseGuidanceState.applyTopDiagnosticHints}
        onFocusComposer={() => {
          setIsContextHealthOpen(false);
          requestAnimationFrame(() => textareaRef.current?.focus());
        }}
        proseVarietyAuto={{
          autoModeEnabled: proseVarietyAuto.autoModeEnabled,
          autoSensitivity: proseVarietyAuto.autoSensitivity,
          activeAutoHintIds: proseVarietyAuto.activeAutoHintIds,
          isUpdatingSettings: proseVarietyAuto.isUpdatingSettings,
          diagnosticsRefreshNonce: proseVarietyAuto.diagnosticsRefreshNonce,
          actorProfile,
          onToggleAutoMode: (enabled) => { void proseVarietyAuto.toggleAutoMode(enabled); },
          onChangeSensitivity: (sensitivity) => { void proseVarietyAuto.setSensitivity(sensitivity); },
          onUnmuteSnooze: (hintId) => { void proseVarietyAuto.unmuteAutoHint(hintId); },
          proseReplace: proseEditActions.proseReplaceModalConfig,
        }}
      />
    </main>
  );
};
