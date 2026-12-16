import React from "react";
import {
  ActiveSlashCommand,
  CampaignRoutingMode,
  CharacterChoiceOption,
  CharacterChoiceSet,
  CharacterRecord,
  ChoicePreviewResponse,
  ComposerPopoverId,
  ComposerTrayId,
  DecomposedUserMessage,
  DiceMode,
  FastMoveComposerProps,
  MechanicsTopicId,
  ModelRoutingConfig,
  NarrativeMode,
  NeighborLocationView,
  TurnNodeRecord,
  TurnRoutingDecision,
} from "../../types";
import {
  buildMentionPickerItems,
  type MentionPickerItem,
  type MentionPickerMode,
} from "../../utils/mentions";
import {
  getSlashCommandSpec,
  type ActiveSlashHint,
  type SlashCommandAvailabilityContext,
  type SlashPickerItem,
} from "../../utils/slashCommands";
import {
  findUpcomingAppointmentConflict,
  resolveCampaignFastTravelTopology,
} from "../../utils/fastTravelRouting";
import { extractActivePlayerPartyAccessContext } from "../../utils/spatialAccessHelpers";
import { resolveBundleDiscoveredState } from "../../utils/actorIdentity";
import { useMagicWand } from "../../hooks/useMagicWand";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { ComposerDrawers } from "./composer/ComposerDrawers";
import { ComposerFooterControls } from "./composer/ComposerFooterControls";
import { ComposerInputArea } from "./composer/ComposerInputArea";
import {
  getEnabledRoutingRules,
  type ChatComposerGmProps,
  type ChatComposerProseGuidanceProps,
} from "./composer/composerHelpers";

export type { ChatComposerGmProps, ChatComposerProseGuidanceProps };

export interface ChatComposerProps {
  composerBarRef: React.RefObject<HTMLFormElement>;
  narratorBtnRef: React.RefObject<HTMLButtonElement>;
  exitsBtnRef: React.RefObject<HTMLButtonElement>;
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  character: CharacterRecord | null;
  editingTurn: TurnNodeRecord | null;
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  activePopover: ComposerPopoverId;
  setActivePopover: React.Dispatch<React.SetStateAction<ComposerPopoverId>>;
  customDirectiveText: string;
  setCustomDirectiveText: React.Dispatch<React.SetStateAction<string>>;
  presentCharacters: CharacterRecord[];
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  stagedChoices: Record<string, CharacterChoiceSet>;
  activeChoiceCharId: string;
  setActiveChoiceCharId: React.Dispatch<React.SetStateAction<string>>;
  activeCharRecord: CharacterRecord | undefined;
  totalStagedOptionsCount: number;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
  setDiceOverride: React.Dispatch<React.SetStateAction<string>>;
  hasActiveGates: boolean;
  choicePreview: ChoicePreviewResponse | null;
  choiceSlashWarning: string | null;
  partySlashWarning?: string | null;
  decomposedInput: DecomposedUserMessage;
  mentionPickerOpen: boolean;
  setMentionPickerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  mentionQuery: string;
  mentionMode?: MentionPickerMode;
  mentionCharacters?: CharacterRecord[];
  mentionSelectedIndex: number;
  setMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  filteredMentionCharacters: CharacterRecord[];
  mentionPickerItems?: MentionPickerItem[];
  onSelectNarrator?: () => void;
  proseGuidance?: ChatComposerProseGuidanceProps;
  activeSlash?: ActiveSlashCommand | null;
  slashPickerOpen?: boolean;
  slashPickerStage?: "command" | "subcommand" | "location";
  slashPickerItems?: SlashPickerItem[];
  slashSelectedIndex?: number;
  setSlashSelectedIndex?: React.Dispatch<React.SetStateAction<number>>;
  slashHardError?: string | null;
  slashSyntaxHint?: ActiveSlashHint | null;
  slashAvailabilityContext?: SlashCommandAvailabilityContext;
  onSelectSlashItem?: (item: SlashPickerItem) => void;
  onDismissSlashPicker?: () => void;
  onClearActiveSlash?: () => void;
  onBackspaceSlashPill?: () => void;
  onInsertSlashFromHelp?: (cmd: ActiveSlashCommand) => void;
  onComposerInputChange?: (value: string, cursorPos: number) => void;
  onComposerCursorChange?: (cursorPos: number) => void;
  inputText: string;
  setInputText: React.Dispatch<React.SetStateAction<string>>;
  isBusy: boolean;
  isStreaming?: boolean;
  isPhase4Running?: boolean;
  onStopTurn?: () => void;
  magicWand: ReturnType<typeof useMagicWand>;
  activeLocationName?: string;
  worldTimestamp?: string | null;
  neighborLocations: NeighborLocationView[];
  handleSelectMention: (char: CharacterRecord) => void;
  handleRemoveMentionChip: (charName: string) => void;
  checkAndTriggerMention: (newText: string, cursorOffset?: number) => void;
  handleInvokeNarrator: (
    mode: NarrativeMode,
    customText?: string,
    elapsedMinutes?: number,
    proseGuidance?: string | null,
    targetWorldTimestamp?: string | null
  ) => void;
  handleInvokeSearch?: (focus?: string) => void;
  searchCooldownRemaining?: number;
  isGmMode?: boolean;
  handleQuickExit: (nb: NeighborLocationView) => void;
  fastMove?: FastMoveComposerProps;
  handleSendCustomDirective: () => void;
  handleClearAllChoices: () => void;
  handleClearCharChoices: (charId: string) => void;
  handleSetDC: (charId: string, dc: number) => void;
  handleAddOption: (charId: string) => void;
  handleUpdateOption: (charId: string, optId: string, patch: Partial<CharacterChoiceOption>) => void;
  handleRemoveOption: (charId: string, optId: string) => void;
  handleCancelEdit: () => void;
  handleSend: (e: React.FormEvent) => void;
  onOpenGmTalk?: () => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  routingConfig?: ModelRoutingConfig | null;
  campaignRoutingMode?: CampaignRoutingMode;
  pinnedRoutingRuleId?: string | null;
  activeStickyRouting?: TurnRoutingDecision | null;
  releaseStickyPending?: boolean;
  nextTurnRouteOverride?: string | null;
  onNextTurnRouteOverrideChange?: (ruleId: string | null) => void;
  onChangeCampaignRoutingMode?: (
    mode: CampaignRoutingMode,
    pinnedRuleId?: string | null
  ) => Promise<void> | void;
  onReleaseStickyRoute?: () => void;
  onUndoReleaseStickyRoute?: () => void;
  gmMode?: ChatComposerGmProps;
}

export const ChatComposer: React.FC<ChatComposerProps> = ({
  composerBarRef,
  narratorBtnRef,
  exitsBtnRef,
  textareaRef,
  character,
  editingTurn,
  activeTray,
  setActiveTray,
  activePopover,
  setActivePopover,
  customDirectiveText,
  setCustomDirectiveText,
  presentCharacters,
  allCampaignCharacters,
  presentCharacterIds,
  stagedChoices,
  activeChoiceCharId,
  setActiveChoiceCharId,
  activeCharRecord,
  totalStagedOptionsCount,
  diceMode,
  setDiceMode,
  diceOverride,
  setDiceOverride,
  hasActiveGates,
  choicePreview,
  choiceSlashWarning,
  partySlashWarning = null,
  decomposedInput,
  mentionPickerOpen,
  setMentionPickerOpen,
  mentionQuery,
  mentionMode = "whisper",
  mentionCharacters,
  mentionSelectedIndex,
  setMentionSelectedIndex,
  filteredMentionCharacters,
  mentionPickerItems,
  onSelectNarrator,
  proseGuidance,
  activeSlash = null,
  slashPickerOpen = false,
  slashPickerStage = "command",
  slashPickerItems = [],
  slashSelectedIndex = 0,
  setSlashSelectedIndex,
  slashHardError = null,
  slashSyntaxHint = null,
  slashAvailabilityContext,
  onSelectSlashItem,
  onDismissSlashPicker,
  onClearActiveSlash,
  onBackspaceSlashPill,
  onInsertSlashFromHelp,
  onComposerInputChange,
  onComposerCursorChange,
  inputText,
  setInputText,
  isBusy,
  isStreaming = false,
  isPhase4Running = false,
  onStopTurn,
  magicWand,
  activeLocationName,
  worldTimestamp = null,
  neighborLocations,
  handleSelectMention,
  handleRemoveMentionChip,
  checkAndTriggerMention,
  handleInvokeNarrator,
  handleInvokeSearch,
  searchCooldownRemaining = 0,
  isGmMode = false,
  handleQuickExit,
  fastMove,
  handleSendCustomDirective,
  handleClearAllChoices,
  handleClearCharChoices,
  handleSetDC,
  handleAddOption,
  handleUpdateOption,
  handleRemoveOption,
  handleCancelEdit,
  handleSend,
  onOpenGmTalk,
  onOpenMechanicsHelp,
  routingConfig = null,
  campaignRoutingMode = "auto",
  pinnedRoutingRuleId = null,
  activeStickyRouting = null,
  releaseStickyPending = false,
  nextTurnRouteOverride = null,
  onNextTurnRouteOverrideChange,
  onChangeCampaignRoutingMode,
  onReleaseStickyRoute,
  onUndoReleaseStickyRoute,
  gmMode,
}) => {
  const [routeMenuOpen, setRouteMenuOpen] = React.useState(false);
  const [travelPickerOpen, setTravelPickerOpen] = React.useState(false);
  const enabledRoutingRules = React.useMemo(
    () => getEnabledRoutingRules(routingConfig),
    [routingConfig]
  );
  const showRouteControls =
    !gmMode?.isActive && Boolean(routingConfig?.enabled);
  const isGmActive = Boolean(gmMode?.isActive);
  const activeSlashSpec =
    !isGmActive && activeSlash ? getSlashCommandSpec(activeSlash.command) : null;
  const effectiveMentionItems =
    mentionPickerItems ??
    buildMentionPickerItems(filteredMentionCharacters, mentionQuery, mentionMode);
  const hasWhispers = decomposedInput.whispers.length > 0;
  const handleSelectNarratorFallback = () => {
    if (onSelectNarrator) {
      onSelectNarrator();
      return;
    }
    if (proseGuidance) {
      setMentionPickerOpen(false);
      proseGuidance.onOpenForNewEntry();
      return;
    }
    const trimmed = inputText.trimEnd();
    const next = trimmed ? `${trimmed}\n@narrator: ` : "@narrator: ";
    setInputText(next);
    setMentionPickerOpen(false);
  };
  const effectiveSlashAvailability: SlashCommandAvailabilityContext =
    slashAvailabilityContext ?? {
      presentCharacterCount: presentCharacters.length,
      eligiblePartyInviteCount: presentCharacters.length,
      inPlayerParty: false,
      isEditingTurn: Boolean(editingTurn),
    };

  const handleFormSubmit = (e: React.FormEvent) => {
    if (isGmActive && gmMode) {
      e.preventDefault();
      gmMode.onSend();
      return;
    }
    handleSend(e);
  };

  return (
    <form
      ref={composerBarRef}
      className={`composer-bar ${isGmActive ? "composer-bar--gm" : ""}`}
      onSubmit={handleFormSubmit}
    >
      <ComposerDrawers
        isGmActive={isGmActive}
        editingTurn={editingTurn}
        activeTray={activeTray}
        setActiveTray={setActiveTray}
        customDirectiveText={customDirectiveText}
        setCustomDirectiveText={setCustomDirectiveText}
        isBusy={isBusy}
        worldTimestamp={worldTimestamp}
        handleInvokeNarrator={handleInvokeNarrator}
        handleSendCustomDirective={handleSendCustomDirective}
        presentCharacters={presentCharacters}
        stagedChoices={stagedChoices}
        activeChoiceCharId={activeChoiceCharId}
        setActiveChoiceCharId={setActiveChoiceCharId}
        activeCharRecord={activeCharRecord}
        totalStagedOptionsCount={totalStagedOptionsCount}
        diceMode={diceMode}
        choicePreview={choicePreview}
        handleClearAllChoices={handleClearAllChoices}
        handleClearCharChoices={handleClearCharChoices}
        handleSetDC={handleSetDC}
        handleAddOption={handleAddOption}
        handleUpdateOption={handleUpdateOption}
        handleRemoveOption={handleRemoveOption}
        onOpenMechanicsHelp={onOpenMechanicsHelp}
        effectiveSlashAvailability={effectiveSlashAvailability}
        onInsertSlashFromHelp={onInsertSlashFromHelp}
        activeStickyRouting={activeStickyRouting}
        releaseStickyPending={releaseStickyPending}
        onReleaseStickyRoute={onReleaseStickyRoute}
        onUndoReleaseStickyRoute={onUndoReleaseStickyRoute}
        proseGuidance={proseGuidance}
      />

      {/* Unified Modern Composer Card */}
      <div className={`composer-card ${isGmActive ? "composer-card--gm" : ""}`}>
        <ComposerInputArea
          textareaRef={textareaRef}
          isGmActive={isGmActive}
          gmMode={gmMode}
          hasWhispers={hasWhispers}
          decomposedInput={decomposedInput}
          proseGuidance={proseGuidance}
          handleRemoveMentionChip={handleRemoveMentionChip}
          mentionPickerOpen={mentionPickerOpen}
          setMentionPickerOpen={setMentionPickerOpen}
          mentionQuery={mentionQuery}
          mentionMode={mentionMode}
          mentionCharacters={mentionCharacters}
          allCampaignCharacters={allCampaignCharacters}
          presentCharacterIds={presentCharacterIds}
          mentionSelectedIndex={mentionSelectedIndex}
          setMentionSelectedIndex={setMentionSelectedIndex}
          effectiveMentionItems={effectiveMentionItems}
          handleSelectMention={handleSelectMention}
          handleSelectNarratorFallback={handleSelectNarratorFallback}
          slashPickerOpen={slashPickerOpen}
          slashPickerStage={slashPickerStage}
          slashPickerItems={slashPickerItems}
          slashSelectedIndex={slashSelectedIndex}
          setSlashSelectedIndex={setSlashSelectedIndex}
          onSelectSlashItem={onSelectSlashItem}
          onDismissSlashPicker={onDismissSlashPicker}
          activeSlashSpec={activeSlashSpec}
          activeSlash={activeSlash}
          onClearActiveSlash={onClearActiveSlash}
          onBackspaceSlashPill={onBackspaceSlashPill}
          slashSyntaxHint={slashSyntaxHint}
          effectiveSlashAvailability={effectiveSlashAvailability}
          editingTurn={editingTurn}
          totalStagedOptionsCount={totalStagedOptionsCount}
          presentCharactersCount={presentCharacters.length}
          activeLocationName={activeLocationName}
          characterName={character?.name ?? presentCharacters[0]?.name ?? "Narrator"}
          inputText={inputText}
          setInputText={setInputText}
          onComposerInputChange={onComposerInputChange}
          onComposerCursorChange={onComposerCursorChange}
          checkAndTriggerMention={checkAndTriggerMention}
          activeTray={activeTray}
          setActiveTray={setActiveTray}
          handleCancelEdit={handleCancelEdit}
          handleSend={handleSend}
          magicWand={magicWand}
          slashHardError={slashHardError}
          partySlashWarning={partySlashWarning}
          choiceSlashWarning={choiceSlashWarning}
        />

        <ComposerFooterControls
          isGmActive={isGmActive}
          gmMode={gmMode}
          narratorBtnRef={narratorBtnRef}
          exitsBtnRef={exitsBtnRef}
          activePopover={activePopover}
          setActivePopover={setActivePopover}
          activeTray={activeTray}
          setActiveTray={setActiveTray}
          onOpenGmTalk={onOpenGmTalk}
          handleInvokeNarrator={handleInvokeNarrator}
          handleInvokeSearch={handleInvokeSearch}
          searchCooldownRemaining={searchCooldownRemaining}
          isGmMode={isGmMode}
          isBusy={isBusy}
          editingTurn={editingTurn}
          neighborLocations={neighborLocations}
          handleQuickExit={handleQuickExit}
          onOpenTravelPicker={
            fastMove?.onTravelToLocation
              ? () => {
                  setActivePopover("none");
                  setTravelPickerOpen(true);
                }
              : undefined
          }
          fastMove={fastMove}
          presentCharacters={presentCharacters}
          totalStagedOptionsCount={totalStagedOptionsCount}
          showRouteControls={showRouteControls}
          routeMenuOpen={routeMenuOpen}
          setRouteMenuOpen={setRouteMenuOpen}
          campaignRoutingMode={campaignRoutingMode}
          pinnedRoutingRuleId={pinnedRoutingRuleId}
          nextTurnRouteOverride={nextTurnRouteOverride}
          enabledRoutingRules={enabledRoutingRules}
          onChangeCampaignRoutingMode={onChangeCampaignRoutingMode}
          onNextTurnRouteOverrideChange={onNextTurnRouteOverrideChange}
          diceMode={diceMode}
          setDiceMode={setDiceMode}
          diceOverride={diceOverride}
          setDiceOverride={setDiceOverride}
          hasActiveGates={hasActiveGates}
          onOpenMechanicsHelp={onOpenMechanicsHelp}
          handleCancelEdit={handleCancelEdit}
          isStreaming={isStreaming}
          isPhase4Running={isPhase4Running}
          onStopTurn={onStopTurn}
          slashHardError={slashHardError}
          partySlashWarning={partySlashWarning}
          inputText={inputText}
          activeSlash={activeSlash}
          onOpenProseGuidance={proseGuidance?.onOpenForNewEntry}
        />
      </div>
      {travelPickerOpen &&
        fastMove?.travelWorld &&
        fastMove.travelBundle &&
        fastMove.travelReachability &&
        fastMove.onTravelToLocation && (() => {
          const travelTopology = resolveCampaignFastTravelTopology(
            fastMove.travelBundle,
            fastMove.travelWorld
          );
          const travelDiscovered = resolveBundleDiscoveredState(
            fastMove.travelBundle
          );
          const accessCtx = extractActivePlayerPartyAccessContext({
            edgeBlockOverrides:
              fastMove.travelBundle.current_world_snapshot?.edge_block_overrides,
            parties: fastMove.travelBundle.current_world_snapshot?.parties,
            characterStates: fastMove.travelBundle.character_states,
            personaTurnState: fastMove.travelBundle.current_persona_turn_state,
            personaSnapshot: fastMove.travelBundle.campaign.persona_snapshot,
            activeLocationId: fastMove.travelBundle.active_location.id,
            campaign: fastMove.travelBundle.campaign,
          });
          return (
          <MapLocationPickerModal
            isOpen={travelPickerOpen}
            pickerMode="single"
            title="Fast Travel to Destination"
            confirmLabel="Travel Here"
            disallowOriginConfirmation={true}
            originLocationId={fastMove.travelBundle.active_location.id}
            playerLocationId={fastMove.travelBundle.active_location.id}
            locations={travelTopology.locations}
            containers={travelTopology.containers}
            edges={travelTopology.edges}
            unlockLore={Boolean(
              fastMove.travelBundle.campaign.world_settings?.unlock_lore
            )}
            revealedEdgeIds={travelDiscovered.revealed_edge_ids}
            visitedLocationIds={travelDiscovered.visited_location_ids}
            edgeBlockOverrides={
              fastMove.travelBundle.current_world_snapshot?.edge_block_overrides ??
              null
            }
            unitKeyItems={[
              ...accessCtx.playerItems,
              ...accessCtx.activePartyEscortItems,
            ]}
            bypassBlockedLinks={[
              ...accessCtx.playerBypassBlockedLinks,
              ...accessCtx.activePartyEscortBypassLinks,
            ]}
            disabledLocationIds={fastMove.travelReachability.disabledLocationIds}
            disabledReasonByLocationId={
              fastMove.travelReachability.disabledReasonByLocationId
            }
            dimmedContainerIds={fastMove.travelReachability.dimmedContainerIds}
            fastTravelRoutesByLocationId={
              fastMove.travelReachability.routesByLocationId
            }
            getSelectionWarning={(locId) =>
              findUpcomingAppointmentConflict({
                bundle: fastMove.travelBundle,
                route: fastMove.travelReachability?.routesByLocationId.get(locId),
                coLocatedPartyNpcIds: fastMove.coLocatedPartyNpcIds ?? [],
              })
            }
            onConfirmSingle={(locId) => {
              setTravelPickerOpen(false);
              fastMove.onTravelToLocation?.(locId);
            }}
            onCancel={() => setTravelPickerOpen(false)}
          />
          );
        })()}
    </form>
  );
};
