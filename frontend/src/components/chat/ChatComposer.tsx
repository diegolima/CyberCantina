import React from "react";
import {
  AlertTriangle,
  AtSign,
  ChevronDown,
  Clock,
  Compass,
  Dices,
  Edit3,
  Eye,
  GitBranch,
  ListChecks,
  Loader2,
  Lock,
  MessageSquare,
  Radio,
  RefreshCw,
  Search,
  Send,
  Signpost,
  Sparkles,
  Square,
  X,
} from "lucide-react";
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
  GmMentionCandidate,
  GmMentionCategory,
  GmMentionRef,
  MechanicsTopicId,
  ModelRoutingConfig,
  NarrativeMode,
  NeighborLocationView,
  TurnNodeRecord,
  TurnRoutingDecision,
} from "../../types";
import { formatStickyRouteStatusText } from "./routingHelpers";
import {
  GM_MENTION_CATEGORIES,
  GM_NAME,
  type GmMentionTrigger,
} from "../../utils/gmMentions";
import {
  buildMentionPickerItems,
  type MentionPickerItem,
  type MentionPickerMode,
} from "../../utils/mentions";
import { shouldEnterSubmitComposer } from "./chatHelpers";

function isCoarsePointerDevice(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(pointer: coarse)").matches
  );
}
import {
  formatDistanceCompact,
  formatExitTravelPhrase,
} from "../../utils/spatialDistance";
import {
  findNextEnabledIndex,
  getSlashCommandSpec,
  isExactZeroArgCommandText,
  type ActiveSlashHint,
  type SlashCommandAvailabilityContext,
  type SlashPickerItem,
} from "../../utils/slashCommands";
import { useMagicWand } from "../../hooks/useMagicWand";
import { MagicWandButton } from "../MagicWandButton";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { CharacterMentionPicker } from "../CharacterMentionPicker";
import { DirectorChoicesDrawer } from "./DirectorChoicesDrawer";
import { GmMentionPopover } from "./GmMentionPopover";
import { SlashCommandIcon, SlashCommandPicker } from "./SlashCommandPicker";
import { SlashHelpTray } from "./SlashHelpTray";

export interface ChatComposerGmProps {
  isActive: boolean;
  isStreaming: boolean;
  isCampaignStreaming: boolean;
  draftText: string;
  pinnedMentions: GmMentionRef[];
  mentionTrigger: GmMentionTrigger | null;
  mentionPopoverOpen: boolean;
  mentionItems: GmMentionCandidate[];
  mentionLoading: boolean;
  mentionSelectedIndex: number;
  onHoverMentionIndex: (idx: number) => void;
  onDraftChange: (nextText: string, cursorPos: number) => void;
  onDraftCursorChange: (cursorPos: number) => void;
  onSelectMentionCategory: (category: GmMentionCategory) => void;
  onSelectMentionCandidate: (candidate: GmMentionCandidate) => void;
  onPopCategoryToBrowse: () => boolean;
  onDismissMentionPopover: () => void;
  onRemovePinnedMention: (ref: GmMentionRef) => void;
  onInsertAtTrigger: () => void;
  onSend: () => void;
  onStop: () => void;
  onToggleOpen: () => void;
  onMinimize: () => void;
}

export interface ChatComposerProps {
  composerBarRef: React.RefObject<HTMLFormElement>;
  narratorBtnRef: React.RefObject<HTMLButtonElement>;
  exitsBtnRef: React.RefObject<HTMLButtonElement>;
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  character: CharacterRecord;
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
  onRemoveNarratorGuidance?: () => void;
  activeSlash?: ActiveSlashCommand | null;
  slashPickerOpen?: boolean;
  slashPickerStage?: "command" | "subcommand";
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
  neighborLocations: NeighborLocationView[];
  handleSelectMention: (char: CharacterRecord) => void;
  handleRemoveMentionChip: (charName: string) => void;
  checkAndTriggerMention: (newText: string, cursorOffset?: number) => void;
  handleInvokeNarrator: (mode: NarrativeMode, customText?: string, elapsedMinutes?: number) => void;
  handleInvokeSearch?: (focus?: string) => void;
  searchCooldownRemaining?: number;
  isGmMode?: boolean;
  handleQuickExit: (nb: NeighborLocationView) => void;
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
  onRemoveNarratorGuidance,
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
  neighborLocations,
  handleSelectMention,
  handleRemoveMentionChip,
  checkAndTriggerMention,
  handleInvokeNarrator,
  handleInvokeSearch,
  searchCooldownRemaining = 0,
  isGmMode = false,
  handleQuickExit,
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
  const enabledRoutingRules = React.useMemo(
    () => (routingConfig?.rules ?? []).filter((r) => r.enabled),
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
  const hasNarratorGuidance = Boolean(
    decomposedInput.prose_guidance ||
      (decomposedInput.narrator_lines && decomposedInput.narrator_lines.length > 0)
  );
  const hasWhispers = decomposedInput.whispers.length > 0;
  const handleSelectNarratorFallback = () => {
    if (onSelectNarrator) {
      onSelectNarrator();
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
        {/* Active Edit Mode Banner */}
        {!isGmActive && editingTurn && (
          <div className="composer-editing-banner">
            <Edit3 size={13} color="var(--accent-amber)" />
            <span>
              Editing <strong>Last Turn</strong> — changes will generate a new swipe branch
            </span>
          </div>
        )}

        {/* Quick Duration Picker Bar */}
        {!isGmActive && activeTray === "pass_time" && (
          <div className="narrator-duration-picker">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <span style={{ fontSize: "0.74rem", color: "var(--accent-amber)", fontWeight: 600, display: "flex", alignItems: "center", gap: 5 }}>
                <Clock size={13} />
                How much in-game time should elapse without player actions?
              </span>
              <button
                type="button"
                className="btn"
                style={{ padding: "1px 6px", border: "none" }}
                onClick={() => setActiveTray("none")}
              >
                <X size={12} />
              </button>
            </div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", undefined, 5)}
              >
                5 min
              </button>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", undefined, 15)}
              >
                15 min
              </button>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", undefined, 30)}
              >
                30 min
              </button>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", undefined, 60)}
              >
                1 hour
              </button>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", undefined, 240)}
              >
                4 hours
              </button>
              <button
                type="button"
                className="btn btn-duration"
                onClick={() => handleInvokeNarrator("advance", "wait until dawn / morning")}
              >
                Until Morning
              </button>
            </div>
          </div>
        )}

        {/* Custom Director Directive Drawer */}
        {!isGmActive && activeTray === "custom_directive" && (
          <div className="narrator-directive-box">
            <div className="narrator-directive-header">
              <Sparkles size={13} color="var(--accent-amber)" />
              <span>Direct the Neutral Narrator</span>
              <span style={{ fontSize: "0.72rem", color: "var(--text-muted)", marginLeft: "auto" }}>
                Objective, sensory, or atmospheric focus
              </span>
              <button
                type="button"
                className="btn"
                style={{ padding: "2px 6px", border: "none" }}
                onClick={() => setActiveTray("none")}
              >
                <X size={12} />
              </button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                type="text"
                className="field-input"
                autoFocus
                placeholder="What should the narrator focus on? (e.g. 'A sudden tremor shakes the catwalk', 'Describe the rain starting outside')..."
                value={customDirectiveText}
                onChange={(e) => setCustomDirectiveText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && customDirectiveText.trim() && !isBusy) {
                    e.preventDefault();
                    handleSendCustomDirective();
                  } else if (e.key === "Escape") {
                    setActiveTray("none");
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-amber"
                style={{ padding: "3px 14px", whiteSpace: "nowrap", display: "flex", alignItems: "center", gap: 5 }}
                disabled={isBusy || !customDirectiveText.trim()}
                onClick={handleSendCustomDirective}
              >
                <Send size={12} />
                Invoke
              </button>
            </div>
          </div>
        )}

        {/* Director Guided Choices Drawer */}
        {!isGmActive && activeTray === "choices" && (
          <DirectorChoicesDrawer
            presentCharacters={presentCharacters}
            stagedChoices={stagedChoices}
            activeChoiceCharId={activeChoiceCharId}
            setActiveChoiceCharId={setActiveChoiceCharId}
            activeCharRecord={activeCharRecord}
            totalStagedOptionsCount={totalStagedOptionsCount}
            diceMode={diceMode}
            choicePreview={choicePreview}
            onClearAll={handleClearAllChoices}
            onClearChar={handleClearCharChoices}
            onSetDC={handleSetDC}
            onAddOption={handleAddOption}
            onUpdateOption={handleUpdateOption}
            onRemoveOption={handleRemoveOption}
            onClose={() => setActiveTray("none")}
            onOpenMechanicsHelp={onOpenMechanicsHelp}
          />
        )}

        {/* Slash Commands /help Reference Tray */}
        {!isGmActive && activeTray === "slash_help" && (
          <SlashHelpTray
            availabilityContext={effectiveSlashAvailability}
            onInsertCommand={(cmd) => onInsertSlashFromHelp?.(cmd)}
            onClose={() => setActiveTray("none")}
          />
        )}

        {/* Active Sticky Route Banner */}
        {!isGmActive && !editingTurn && (activeStickyRouting || releaseStickyPending) && (
          <div className="composer-sticky-route-bar" role="status">
            <div className="composer-sticky-route-info">
              <GitBranch size={13} aria-hidden="true" />
              <span>
                {releaseStickyPending
                  ? "Next turn will return to Primary model"
                  : activeStickyRouting
                    ? formatStickyRouteStatusText(activeStickyRouting)
                    : ""}
              </span>
            </div>
            {releaseStickyPending ? (
              <button
                type="button"
                className="btn composer-sticky-route-btn"
                onClick={() => onUndoReleaseStickyRoute?.()}
              >
                Keep Route
              </button>
            ) : (
              <button
                type="button"
                className="btn composer-sticky-route-btn"
                onClick={() => onReleaseStickyRoute?.()}
              >
                Return to Primary
              </button>
            )}
          </div>
        )}

        {/* Unified Modern Composer Card */}
        <div className={`composer-card ${isGmActive ? "composer-card--gm" : ""}`}>
          {isGmActive && gmMode && gmMode.pinnedMentions.length > 0 && (
            <div className="gm-mention-chips">
              {gmMode.pinnedMentions.map((ref) => (
                <span key={`${ref.kind}:${ref.id}`} className="gm-mention-chip">
                  <span className="gm-mention-chip-kind">{ref.kind}</span>
                  <span>@{ref.label}</span>
                  <button
                    type="button"
                    className="gm-mention-chip-remove"
                    onClick={() => gmMode.onRemovePinnedMention(ref)}
                    aria-label={`Remove @${ref.label}`}
                  >
                    <X size={10} />
                  </button>
                </span>
              ))}
            </div>
          )}
          {!isGmActive && (hasWhispers || hasNarratorGuidance) && (
            <div className="composer-mention-chips-strip">
              <span className="composer-mention-chips-label">
                {hasWhispers && hasNarratorGuidance
                  ? "Active Cues:"
                  : hasNarratorGuidance
                  ? "Prose Guidance:"
                  : "Targeted Whispers:"}
              </span>
              {hasNarratorGuidance && (
                <div className="composer-mention-chip composer-mention-chip--narrator">
                  <Sparkles size={11} />
                  <span className="mention-chip-name">@narrator</span>
                  <span className="mention-badge-ephemeral">
                    Prose Guidance (this turn)
                  </span>
                  <button
                    type="button"
                    className="mention-chip-remove"
                    onClick={() =>
                      onRemoveNarratorGuidance
                        ? onRemoveNarratorGuidance()
                        : handleRemoveMentionChip("narrator")
                    }
                    aria-label="Remove @narrator guidance"
                    title="Remove @narrator guidance"
                  >
                    <X size={11} />
                  </button>
                </div>
              )}
              {decomposedInput.whispers.map((w) => (
                <div key={w.character_id} className="composer-mention-chip">
                  <span className="mention-chip-name">@{w.character_name}</span>
                  {w.target_scope === "local" ? (
                    <span className="mention-badge-present">
                      <span className="presence-dot emerald" />
                      In Location
                    </span>
                  ) : (
                    <span className="mention-badge-remote">
                      <Radio size={9} />
                      Comms
                    </span>
                  )}
                  {w.speech_parts.length > 0 && (
                    <span
                      className="mention-chip-tag speech"
                      title="Spoken dialogue (in quotes)"
                    >
                      <MessageSquare size={10} />
                      {w.speech_parts.length}
                    </span>
                  )}
                  {w.sensory_parts.length > 0 && (
                    <span
                      className="mention-chip-tag sensory"
                      title="Sensory / perception whisper (outside quotes)"
                    >
                      <Eye size={10} />
                      {w.sensory_parts.length}
                    </span>
                  )}
                  <button
                    type="button"
                    className="mention-chip-remove"
                    onClick={() => handleRemoveMentionChip(w.character_name)}
                    title={`Remove whisper to ${w.character_name}`}
                  >
                    <X size={11} />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div className="composer-input-wrapper">
            {isGmActive && gmMode ? (
              <>
                {gmMode.mentionPopoverOpen && gmMode.mentionTrigger && (
                  <GmMentionPopover
                    trigger={gmMode.mentionTrigger}
                    items={gmMode.mentionItems}
                    loading={gmMode.mentionLoading}
                    selectedIndex={gmMode.mentionSelectedIndex}
                    onHoverIndex={gmMode.onHoverMentionIndex}
                    onSelectCategory={gmMode.onSelectMentionCategory}
                    onSelectCandidate={gmMode.onSelectMentionCandidate}
                  />
                )}
                <div className="composer-plain-input-row">
                  <textarea
                    ref={textareaRef}
                    className="composer-textarea composer-textarea--gm"
                    placeholder={`Ask ${GM_NAME} (OOC) — type @ to browse Characters, Lore, Locations, Containers, or Turns...`}
                    value={gmMode.draftText}
                    disabled={gmMode.isCampaignStreaming}
                    onChange={(e) => {
                      const val = e.target.value;
                      const cursor = e.target.selectionStart ?? val.length;
                      gmMode.onDraftChange(val, cursor);
                    }}
                    onClick={(e) => {
                      const cursor =
                        e.currentTarget.selectionStart ?? gmMode.draftText.length;
                      gmMode.onDraftCursorChange(cursor);
                    }}
                    onKeyUp={(e) => {
                      if (
                        ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)
                      ) {
                        const cursor =
                          e.currentTarget.selectionStart ??
                          gmMode.draftText.length;
                        gmMode.onDraftCursorChange(cursor);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (gmMode.mentionPopoverOpen && gmMode.mentionTrigger) {
                        const isBrowse = gmMode.mentionTrigger.mode === "browse";
                        const listLen = isBrowse
                          ? GM_MENTION_CATEGORIES.length
                          : gmMode.mentionItems.length;

                        if (e.key === "ArrowDown" && listLen > 0) {
                          e.preventDefault();
                          gmMode.onHoverMentionIndex(
                            (gmMode.mentionSelectedIndex + 1) % listLen
                          );
                          return;
                        }
                        if (e.key === "ArrowUp" && listLen > 0) {
                          e.preventDefault();
                          gmMode.onHoverMentionIndex(
                            (gmMode.mentionSelectedIndex - 1 + listLen) % listLen
                          );
                          return;
                        }
                        if (
                          (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) &&
                          listLen > 0
                        ) {
                          e.preventDefault();
                          if (isBrowse) {
                            const cat =
                              GM_MENTION_CATEGORIES[gmMode.mentionSelectedIndex] ??
                              GM_MENTION_CATEGORIES[0];
                            if (cat) gmMode.onSelectMentionCategory(cat.id);
                          } else {
                            const cand =
                              gmMode.mentionItems[gmMode.mentionSelectedIndex] ??
                              gmMode.mentionItems[0];
                            if (cand) gmMode.onSelectMentionCandidate(cand);
                          }
                          return;
                        }
                        if (e.key === "Escape") {
                          e.preventDefault();
                          e.stopPropagation();
                          gmMode.onDismissMentionPopover();
                          return;
                        }
                      }

                      if (
                        e.key === "Backspace" &&
                        !e.ctrlKey &&
                        !e.metaKey &&
                        !e.altKey &&
                        e.currentTarget.selectionStart ===
                          e.currentTarget.selectionEnd
                      ) {
                        if (gmMode.onPopCategoryToBrowse()) {
                          e.preventDefault();
                          return;
                        }
                      }

                      if (e.key === "Escape") {
                        e.preventDefault();
                        e.stopPropagation();
                        gmMode.onMinimize();
                        return;
                      }

                      if (shouldEnterSubmitComposer(e, isCoarsePointerDevice())) {
                        e.preventDefault();
                        gmMode.onSend();
                      }
                    }}
                  />
                </div>
              </>
            ) : (
              <>
                <CharacterMentionPicker
                  isOpen={mentionPickerOpen}
                  filterText={mentionQuery}
                  characters={mentionCharacters ?? allCampaignCharacters}
                  presentCharacterIds={presentCharacterIds}
                  selectedIndex={mentionSelectedIndex}
                  mode={mentionMode}
                  onSelect={handleSelectMention}
                  onSelectNarrator={handleSelectNarratorFallback}
                  onClose={() => setMentionPickerOpen(false)}
                />
                <SlashCommandPicker
                  isOpen={slashPickerOpen && !mentionPickerOpen}
                  stage={slashPickerStage}
                  items={slashPickerItems}
                  selectedIndex={slashSelectedIndex}
                  onSelect={(item) => onSelectSlashItem?.(item)}
                  onHoverIndex={(idx) => setSlashSelectedIndex?.(idx)}
                  onClose={() => onDismissSlashPicker?.()}
                />
                <div
                  className={
                    activeSlashSpec
                      ? "composer-pill-input-row"
                      : "composer-plain-input-row"
                  }
                >
                  {activeSlashSpec && activeSlash && (
                    <span
                      className={`composer-slash-pill composer-slash-pill--${activeSlashSpec.accent}`}
                      data-command={activeSlashSpec.id}
                    >
                      <SlashCommandIcon iconKey={activeSlashSpec.iconKey} size={13} />
                      <span className="composer-slash-pill-label">
                        {activeSlashSpec.name}
                      </span>
                      {activeSlash.subcommand && (
                        <span className="composer-slash-subpill">
                          {activeSlash.subcommand}
                        </span>
                      )}
                      <button
                        type="button"
                        className="composer-slash-pill-clear"
                        onClick={() => onClearActiveSlash?.()}
                        aria-label={`Remove /${activeSlashSpec.name} command`}
                        title={`Remove /${activeSlashSpec.name} (Backspace at start)`}
                      >
                        <X size={11} />
                      </button>
                    </span>
                  )}
                  <textarea
                    ref={textareaRef}
                    className={
                      activeSlashSpec
                        ? "composer-textarea composer-textarea--with-pill"
                        : "composer-textarea"
                    }
                    placeholder={
                      activeSlashSpec
                        ? slashSyntaxHint?.placeholder || "Press Enter to run..."
                        : editingTurn
                        ? "Edit your action or dialogue... (Modify text, @whispers, dice, or staged choices)"
                        : totalStagedOptionsCount > 0
                        ? "Optional user action / dialogue (Leave blank to let characters act on your staged choices)..."
                        : presentCharacters.length === 0
                        ? `You are alone in ${activeLocationName || "this location"}. Describe your action... (Type / for commands, @ for comms)`
                        : `Write your action or dialogue to ${character.name}... (Type / for commands, @ for whispers)`
                    }
                    value={inputText}
                    onChange={(e) => {
                      const val = e.target.value;
                      const cursor = e.target.selectionStart ?? val.length;
                      if (onComposerInputChange) {
                        onComposerInputChange(val, cursor);
                      } else {
                        setInputText(val);
                        checkAndTriggerMention(val, cursor);
                      }
                    }}
                    onClick={(e) => {
                      const cursor =
                        e.currentTarget.selectionStart ?? inputText.length;
                      onComposerCursorChange?.(cursor);
                    }}
                    onKeyUp={(e) => {
                      if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
                        const cursor =
                          e.currentTarget.selectionStart ?? inputText.length;
                        if (onComposerCursorChange) {
                          onComposerCursorChange(cursor);
                        } else {
                          checkAndTriggerMention(inputText, cursor);
                        }
                      }
                    }}
                    onKeyDown={(e) => {
                      if (mentionPickerOpen && effectiveMentionItems.length > 0) {
                        if (e.key === "ArrowDown") {
                          e.preventDefault();
                          setMentionSelectedIndex(
                            (prev) => (prev + 1) % effectiveMentionItems.length
                          );
                          return;
                        }
                        if (e.key === "ArrowUp") {
                          e.preventDefault();
                          setMentionSelectedIndex(
                            (prev) =>
                              (prev - 1 + effectiveMentionItems.length) %
                              effectiveMentionItems.length
                          );
                          return;
                        }
                        if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) {
                          e.preventDefault();
                          const picked =
                            effectiveMentionItems[mentionSelectedIndex] ||
                            effectiveMentionItems[0];
                          if (picked) {
                            if (picked.kind === "narrator") {
                              handleSelectNarratorFallback();
                            } else {
                              handleSelectMention(picked.character);
                            }
                          }
                          return;
                        }
                        if (e.key === "Escape") {
                          e.preventDefault();
                          e.stopPropagation();
                          setMentionPickerOpen(false);
                          return;
                        }
                      }
                      if (
                        slashPickerOpen &&
                        slashPickerItems.length > 0 &&
                        !mentionPickerOpen
                      ) {
                        if (e.key === "ArrowDown") {
                          e.preventDefault();
                          setSlashSelectedIndex?.((prev) =>
                            findNextEnabledIndex(slashPickerItems, prev, 1)
                          );
                          return;
                        }
                        if (e.key === "ArrowUp") {
                          e.preventDefault();
                          setSlashSelectedIndex?.((prev) =>
                            findNextEnabledIndex(slashPickerItems, prev, -1)
                          );
                          return;
                        }
                        if (e.key === "Tab") {
                          e.preventDefault();
                          const picked =
                            slashPickerItems[slashSelectedIndex] ||
                            slashPickerItems.find((item) => item.available);
                          if (picked && picked.available) {
                            onSelectSlashItem?.(picked);
                          }
                          return;
                        }
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          if (
                            slashPickerStage === "command" &&
                            isExactZeroArgCommandText(
                              inputText,
                              effectiveSlashAvailability
                            ) !== null
                          ) {
                            handleSend(e);
                            return;
                          }
                          const picked =
                            slashPickerItems[slashSelectedIndex] ||
                            slashPickerItems.find((item) => item.available);
                          if (picked && picked.available) {
                            onSelectSlashItem?.(picked);
                          }
                          return;
                        }
                        if (e.key === "Escape") {
                          e.preventDefault();
                          e.stopPropagation();
                          onDismissSlashPicker?.();
                          return;
                        }
                      }
                      if (
                        e.key === "Backspace" &&
                        !e.ctrlKey &&
                        !e.metaKey &&
                        !e.altKey &&
                        activeSlash !== null &&
                        e.currentTarget.selectionStart === 0 &&
                        e.currentTarget.selectionEnd === 0
                      ) {
                        e.preventDefault();
                        onBackspaceSlashPill?.();
                        return;
                      }
                      if (e.key === "Escape") {
                        if (activeTray !== "none") {
                          e.preventDefault();
                          e.stopPropagation();
                          setActiveTray("none");
                          return;
                        }
                        if (editingTurn) {
                          e.preventDefault();
                          e.stopPropagation();
                          handleCancelEdit();
                          return;
                        }
                      }
                      if (
                        (e.altKey && e.shiftKey && (e.key === "E" || e.key === "e")) ||
                        (e.ctrlKey && e.shiftKey && (e.key === "E" || e.key === "e"))
                      ) {
                        e.preventDefault();
                        if (magicWand.canEnrich) {
                          magicWand.triggerEnrich("auto");
                        }
                        return;
                      }
                      if (shouldEnterSubmitComposer(e, isCoarsePointerDevice())) {
                        e.preventDefault();
                        handleSend(e);
                      }
                    }}
                  />
                </div>
                <div className="composer-wand-slot">
                  <MagicWandButton
                    wand={magicWand}
                    isInputEmpty={!inputText.trim() && !activeSlash}
                    isSlashCommand={
                      Boolean(activeSlash) || inputText.trim().startsWith("/")
                    }
                  />
                </div>
              </>
            )}
          </div>

          {!isGmActive &&
            (slashHardError ? (
              <div className="party-slash-warning" role="alert">
                <AlertTriangle size={12} />
                <span>{slashHardError}</span>
              </div>
            ) : partySlashWarning ? (
              <div className="party-slash-warning" role="alert">
                <AlertTriangle size={12} />
                <span>{partySlashWarning}</span>
              </div>
            ) : choiceSlashWarning ? (
              <div
                style={{
                  padding: "5px 12px",
                  fontSize: "0.72rem",
                  color: "var(--accent-amber)",
                  background: "rgba(245, 158, 11, 0.08)",
                  borderTop: "1px solid rgba(245, 158, 11, 0.2)",
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <AlertTriangle size={12} />
                <span>{choiceSlashWarning}</span>
              </div>
            ) : slashSyntaxHint?.showStrip ? (
              <div className="composer-slash-hint">
                <code>{slashSyntaxHint.syntax}</code>
                <span className="composer-slash-hint-example">
                  e.g. {slashSyntaxHint.example}
                </span>
              </div>
            ) : null)}

          {/* Composer Footer Bar */}
          {isGmActive && gmMode ? (
            <div className="composer-footer composer-footer--gm">
              <div className="composer-footer-left">
                <button
                  type="button"
                  className="btn composer-action-btn gm-talk-trigger-btn gm-talk-trigger-btn--active"
                  aria-pressed="true"
                  aria-label="Minimize GM Talk"
                  onClick={gmMode.onToggleOpen}
                  title="Minimize GM Talk and return to story composer (Esc)"
                >
                  <Compass size={12} color="var(--accent-violet)" />
                  <span className="composer-action-label">GM Talk</span>
                </button>

                <button
                  type="button"
                  className="btn composer-action-btn gm-browse-btn"
                  aria-label="Browse mentions with @"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={gmMode.onInsertAtTrigger}
                  title="Browse Characters, Lore, Locations, Containers, or Turns [@]"
                >
                  <AtSign size={12} color="var(--accent-violet)" />
                  <span>Browse @</span>
                </button>
              </div>

              <div className="composer-footer-right">
                <button
                  type="button"
                  className="btn composer-action-btn gm-minimize-btn"
                  aria-label="Minimize GM Talk"
                  onClick={gmMode.onMinimize}
                  title="Minimize GM Talk (Esc)"
                >
                  <ChevronDown size={13} />
                  <span className="composer-action-label">Minimize</span>
                </button>

                {gmMode.isStreaming ? (
                  <button
                    type="button"
                    className="btn gm-stop-btn"
                    onClick={gmMode.onStop}
                    title="Stop Neuromancer reply"
                  >
                    <Square size={12} />
                    <span>Stop</span>
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="btn gm-send-btn"
                    disabled={
                      !gmMode.draftText.trim() || gmMode.isCampaignStreaming
                    }
                    title={`Send OOC question to ${GM_NAME} (Enter)`}
                  >
                    <Send size={13} />
                    <span>Ask GM</span>
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div className="composer-footer">
              <div className="composer-footer-left">
                {/* GM Talk Button (immediately left of Narrator) */}
                <button
                  type="button"
                  className="btn composer-action-btn gm-talk-trigger-btn"
                  aria-pressed="false"
                  aria-label="GM Talk"
                  onClick={() => {
                    setActivePopover("none");
                    if (gmMode) {
                      gmMode.onToggleOpen();
                    } else {
                      onOpenGmTalk?.();
                    }
                  }}
                  title={
                    gmMode?.isStreaming
                      ? `${GM_NAME} is replying… click to reopen GM Talk [/gm]`
                      : `Talk to ${GM_NAME} (GM) — Discuss world lore, state, and past turns out of character [/gm]`
                  }
                >
                  <Compass size={12} color="var(--accent-violet)" />
                  <span className="composer-action-label">GM Talk</span>
                  {gmMode?.isStreaming && (
                    <span
                      className="gm-talk-streaming-dot"
                      aria-label="GM reply streaming"
                    />
                  )}
                </button>

              {/* Narrator Dropdown Trigger & Popover */}
              <div className="composer-popover-anchor">
                <button
                  ref={narratorBtnRef}
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded={activePopover === "narrator"}
                  aria-label="Narrator actions"
                  className={`btn composer-action-btn ${
                    activePopover === "narrator" ? "active" : ""
                  }`}
                  onClick={() =>
                    setActivePopover((prev) =>
                      prev === "narrator" ? "none" : "narrator"
                    )
                  }
                  title="Narrator actions (Look Around, Pass Time, Complication, Custom Directive)"
                >
                  <Eye size={12} color="var(--accent-cyan)" />
                  <span className="composer-action-label">Narrator</span>
                  <ChevronDown
                    size={11}
                    className="composer-action-caret"
                    style={{ opacity: 0.7 }}
                  />
                </button>

                {activePopover === "narrator" && (
                  <div className="composer-flyout-menu" role="menu">
                    <button
                      type="button"
                      role="menuitem"
                      className="composer-flyout-item"
                      onClick={() => handleInvokeNarrator("describe")}
                    >
                      <Eye size={13} color="var(--accent-cyan)" />
                      <div className="composer-flyout-item-text">
                        <strong>Look Around</strong>
                        <span>Sensory description of current scene [/look]</span>
                      </div>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="composer-flyout-item"
                      onClick={() => {
                        setActivePopover("none");
                        setActiveTray("pass_time");
                      }}
                    >
                      <Clock size={13} color="var(--accent-amber)" />
                      <div className="composer-flyout-item-text">
                        <strong>Pass Time...</strong>
                        <span>Advance in-game clock without action [/wait]</span>
                      </div>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="composer-flyout-item"
                      onClick={() => handleInvokeNarrator("complication")}
                    >
                      <AlertTriangle size={13} color="var(--accent-rose)" />
                      <div className="composer-flyout-item-text">
                        <strong>Complication</strong>
                        <span>Introduce unexpected external event [/event]</span>
                      </div>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="composer-flyout-item"
                      onClick={() => {
                        setActivePopover("none");
                        setActiveTray("custom_directive");
                      }}
                    >
                      <Sparkles size={13} color="var(--accent-amber)" />
                      <div className="composer-flyout-item-text">
                        <strong>Custom Directive...</strong>
                        <span>Direct narrator with custom guidance [/narrate]</span>
                      </div>
                    </button>
                  </div>
                )}
              </div>

              {/* Dedicated Room Search Button */}
              {handleInvokeSearch && (
                <button
                  type="button"
                  aria-label="Search Room"
                  className="btn composer-action-btn"
                  disabled={
                    isBusy ||
                    Boolean(editingTurn) ||
                    searchCooldownRemaining > 0
                  }
                  onClick={() => handleInvokeSearch()}
                  title={
                    searchCooldownRemaining > 0
                      ? `Search on cooldown in this room (${searchCooldownRemaining} turn${
                          searchCooldownRemaining === 1 ? "" : "s"
                        } remaining)`
                      : isGmMode
                      ? "Search the current room for hidden props & secrets [/search] (GM Mode bypasses cooldown)"
                      : "Search the current room for hidden props & secrets (DC 12) [/search]"
                  }
                >
                  <Search size={12} color="var(--accent-amber)" />
                  <span className="composer-action-label">Search</span>
                  {searchCooldownRemaining > 0 && (
                    <span className="composer-count-badge composer-count-badge--muted">
                      {searchCooldownRemaining}t
                    </span>
                  )}
                </button>
              )}

              {/* Quick Exits Dropdown Trigger & Popover */}
              <div className="composer-popover-anchor">
                <button
                  ref={exitsBtnRef}
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded={activePopover === "exits"}
                  aria-label={`Exits (${neighborLocations.length})`}
                  className={`btn composer-action-btn ${
                    activePopover === "exits" ? "active" : ""
                  }`}
                  disabled={neighborLocations.length === 0}
                  onClick={() =>
                    setActivePopover((prev) =>
                      prev === "exits" ? "none" : "exits"
                    )
                  }
                  title="Immediate exits from this location"
                >
                  <Signpost size={12} color="var(--accent-cyan)" />
                  <span className="composer-action-label">
                    Exits
                    <span className="composer-exits-count">
                      {" "}
                      ({neighborLocations.length})
                    </span>
                  </span>
                  <ChevronDown
                    size={11}
                    className="composer-action-caret"
                    style={{ opacity: 0.7 }}
                  />
                </button>

                {activePopover === "exits" &&
                  neighborLocations.length > 0 && (
                    <div className="composer-flyout-menu exits-menu" role="menu">
                      <div className="composer-flyout-header">
                        <Signpost size={11} />
                        <span>Connected Paths (Click to Travel)</span>
                      </div>
                      {neighborLocations.map((nb) => (
                        <button
                          key={nb.edge_id}
                          type="button"
                          role="menuitem"
                          className="composer-flyout-item exit-item"
                          disabled={isBusy}
                          onClick={() => handleQuickExit(nb)}
                        >
                          <span className="exit-compass-tag">
                            {nb.compass_direction || "PATH"}
                          </span>
                          <div className="composer-flyout-item-text">
                            <strong>{nb.destination.name}</strong>
                            <span>
                              via {nb.direction_label} •{" "}
                              {formatDistanceCompact(nb.distance_meters)} (
                              {formatExitTravelPhrase(
                                nb.distance_meters,
                                nb.speed_modifier,
                                nb.travel_mode
                              )}
                              )
                              {(nb.obstacles?.length ?? 0) > 0 &&
                                ` • ${nb.obstacles.slice(0, 2).join(", ")}${
                                  nb.obstacles.length > 2 ? "…" : ""
                                }`}
                            </span>
                          </div>
                          {nb.is_blocked && (
                            <span
                              className="badge badge-locked"
                              title={
                                (nb.obstacles?.length ?? 0) > 0
                                  ? `Blocked (${nb.obstacles.join(", ")})`
                                  : "Blocked passage"
                              }
                            >
                              <Lock size={10} />
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
              </div>

              {/* Director Choices Button */}
              <button
                type="button"
                aria-label="Director Choices"
                className={`btn composer-action-btn ${
                  activeTray === "choices" ? "active" : ""
                } ${
                  totalStagedOptionsCount > 0 ? "composer-choices-btn--staged" : ""
                }`}
                disabled={presentCharacters.length === 0}
                onClick={() => {
                  setActivePopover("none");
                  setActiveTray((prev) =>
                    prev === "choices" ? "none" : "choices"
                  );
                }}
                title={
                  presentCharacters.length === 0
                    ? "No characters present in this location to guide"
                    : "Present character choices to guide cognition [/choice]"
                }
              >
                <ListChecks
                  size={12}
                  color={
                    totalStagedOptionsCount > 0
                      ? "var(--emerald-fg)"
                      : "var(--accent-emerald)"
                  }
                />
                <span className="composer-action-label">Choices</span>
                {totalStagedOptionsCount > 0 && (
                  <span className="composer-count-badge">
                    {totalStagedOptionsCount}
                  </span>
                )}
              </button>
            </div>

            <div className="composer-footer-right">
              {showRouteControls && (
                <div className="composer-popover-anchor">
                  <button
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded={routeMenuOpen}
                    aria-label="Situational Route"
                    disabled={isBusy}
                    className={`btn composer-action-btn composer-route-btn${
                      campaignRoutingMode === "pinned" || nextTurnRouteOverride
                        ? " composer-route-btn--active"
                        : campaignRoutingMode === "off"
                          ? " composer-route-btn--off"
                          : ""
                    }`}
                    onClick={() => setRouteMenuOpen((prev) => !prev)}
                    title="Control campaign model routing (Auto / Off / Pin / Next-turn override)"
                  >
                    <GitBranch size={12} aria-hidden="true" />
                    <span className="composer-action-label">
                      {nextTurnRouteOverride
                        ? nextTurnRouteOverride === "primary"
                          ? "Next: Primary"
                          : `Next: ${
                              enabledRoutingRules.find(
                                (r) => r.id === nextTurnRouteOverride
                              )?.name ?? "Rule"
                            }`
                        : campaignRoutingMode === "off"
                          ? "Route: Off"
                          : campaignRoutingMode === "pinned"
                            ? `Pin: ${
                                enabledRoutingRules.find(
                                  (r) => r.id === pinnedRoutingRuleId
                                )?.name ?? "Rule"
                              }`
                            : "Route: Auto"}
                    </span>
                    <ChevronDown size={11} className="composer-action-caret" />
                  </button>

                  {routeMenuOpen && (
                    <div
                      className="composer-flyout-menu composer-route-menu"
                      role="menu"
                    >
                      <div className="composer-flyout-header">
                        <GitBranch size={11} />
                        <span>Campaign Routing Mode</span>
                      </div>
                      <button
                        type="button"
                        role="menuitem"
                        className={`composer-flyout-item${
                          campaignRoutingMode === "auto" ? " active" : ""
                        }`}
                        onClick={() => {
                          setRouteMenuOpen(false);
                          void onChangeCampaignRoutingMode?.("auto", null);
                        }}
                      >
                        <div className="composer-flyout-item-text">
                          <strong>Auto</strong>
                          <span>Classify turns &amp; match situational rules</span>
                        </div>
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className={`composer-flyout-item${
                          campaignRoutingMode === "off" ? " active" : ""
                        }`}
                        onClick={() => {
                          setRouteMenuOpen(false);
                          void onChangeCampaignRoutingMode?.("off", null);
                        }}
                      >
                        <div className="composer-flyout-item-text">
                          <strong>Off</strong>
                          <span>Always use Primary Actor in this campaign</span>
                        </div>
                      </button>
                      {enabledRoutingRules.map((rule) => (
                        <button
                          key={`pin-${rule.id}`}
                          type="button"
                          role="menuitem"
                          className={`composer-flyout-item${
                            campaignRoutingMode === "pinned" &&
                            pinnedRoutingRuleId === rule.id
                              ? " active"
                              : ""
                          }`}
                          onClick={() => {
                            setRouteMenuOpen(false);
                            void onChangeCampaignRoutingMode?.("pinned", rule.id);
                          }}
                        >
                          <div className="composer-flyout-item-text">
                            <strong>Pin: {rule.name}</strong>
                            <span>{rule.actor_profile.model}</span>
                          </div>
                        </button>
                      ))}

                      <div className="composer-flyout-header">
                        <span>One-Shot Next Turn Override</span>
                      </div>
                      {nextTurnRouteOverride && (
                        <button
                          type="button"
                          role="menuitem"
                          className="composer-flyout-item"
                          onClick={() => {
                            setRouteMenuOpen(false);
                            onNextTurnRouteOverrideChange?.(null);
                          }}
                        >
                          <div className="composer-flyout-item-text">
                            <strong>Clear Next-Turn Override</strong>
                            <span>Resume normal campaign mode</span>
                          </div>
                        </button>
                      )}
                      <button
                        type="button"
                        role="menuitem"
                        className={`composer-flyout-item${
                          nextTurnRouteOverride === "primary" ? " active" : ""
                        }`}
                        onClick={() => {
                          setRouteMenuOpen(false);
                          onNextTurnRouteOverrideChange?.("primary");
                        }}
                      >
                        <div className="composer-flyout-item-text">
                          <strong>Next turn: Primary Model</strong>
                          <span>Force primary model once</span>
                        </div>
                      </button>
                      {enabledRoutingRules.map((rule) => (
                        <button
                          key={`once-${rule.id}`}
                          type="button"
                          role="menuitem"
                          className={`composer-flyout-item${
                            nextTurnRouteOverride === rule.id ? " active" : ""
                          }`}
                          onClick={() => {
                            setRouteMenuOpen(false);
                            onNextTurnRouteOverrideChange?.(rule.id);
                          }}
                        >
                          <div className="composer-flyout-item-text">
                            <strong>Next turn: {rule.name}</strong>
                            <span>Force rule once ({rule.actor_profile.model})</span>
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Dice Mode Toggle & Override Input */}
              <button
                type="button"
                className={`btn btn-dice-toggle btn-dice-toggle--${diceMode}`}
                onClick={() => {
                  setDiceMode((prev) => {
                    if (prev === "auto") return "forced";
                    if (prev === "forced") {
                      setDiceOverride("");
                      if (hasActiveGates) {
                        return "auto";
                      }
                      return "disabled";
                    }
                    return "auto";
                  });
                }}
                title={
                  hasActiveGates
                    ? "Dice Mode: Auto or Forced (Disabled locked while gate choices are active)"
                    : "Dice Mode: Click to cycle between auto, forced, and disabled"
                }
              >
                <Dices size={13} />
                <span>{diceMode}</span>
              </button>
              <MechanicsHelpButton
                topicId="dice-modes"
                label="d20 Modes & Checks"
                onOpenHelp={onOpenMechanicsHelp}
              />

              {diceMode === "forced" && (
                <input
                  type="number"
                  min={1}
                  max={20}
                  placeholder="rnd"
                  value={diceOverride}
                  onChange={(e) => setDiceOverride(e.target.value)}
                  className={`field-input composer-dice-override-input ${
                    diceOverride.trim() !== "" &&
                    (isNaN(parseInt(diceOverride, 10)) ||
                      parseInt(diceOverride, 10) < 1 ||
                      parseInt(diceOverride, 10) > 20)
                      ? "dice-input-invalid"
                      : ""
                  }`}
                  title="Manual d20 roll (1-20), or blank for forced random"
                />
              )}

              {/* Cancel Edit Button (when editing) */}
              {editingTurn && (
                <button
                  type="button"
                  className="btn composer-cancel-btn"
                  aria-label="Cancel editing"
                  onClick={handleCancelEdit}
                  title="Cancel editing and restore previous draft (Escape)"
                >
                  <X size={13} />
                  <span className="composer-action-label">Cancel</span>
                </button>
              )}

              {/* Stop (Phases 1-4), Finalizing (Phase 5), or Send / Save & Swipe Button */}
              {isStreaming && onStopTurn ? (
                <button
                  type="button"
                  className="btn composer-stop-btn"
                  onClick={onStopTurn}
                  title="Stop generating turn"
                >
                  <Square size={12} />
                  <span>Stop</span>
                </button>
              ) : (
                <button
                  type="submit"
                  className="btn btn-amber composer-send-btn"
                  disabled={
                    isBusy ||
                    Boolean(slashHardError) ||
                    Boolean(partySlashWarning) ||
                    (!inputText.trim() &&
                      !activeSlash &&
                      totalStagedOptionsCount === 0) ||
                    (diceMode === "forced" &&
                      diceOverride.trim() !== "" &&
                      (isNaN(parseInt(diceOverride, 10)) ||
                        parseInt(diceOverride, 10) < 1 ||
                        parseInt(diceOverride, 10) > 20))
                  }
                  title={
                    isPhase4Running
                      ? "Finalizing world & character updates…"
                      : editingTurn
                      ? "Save modifications and generate a new swipe branch (Enter)"
                      : "Send turn (Enter)"
                  }
                >
                  {isPhase4Running ? (
                    <>
                      <Loader2 size={13} className="spin" />
                      <span>Finalizing…</span>
                    </>
                  ) : editingTurn ? (
                    <>
                      <RefreshCw size={13} className={isBusy ? "spinning" : ""} />
                      <span>
                        Save<span className="composer-action-label"> &amp; Swipe</span>
                      </span>
                    </>
                  ) : (
                    <>
                      <Send size={14} />
                      <span>Send</span>
                    </>
                  )}
                </button>
              )}
            </div>
          </div>
          )}
        </div>
      </form>
  );
};
