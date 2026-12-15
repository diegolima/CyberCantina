import React from "react";
import { AlertTriangle, Eye, MessageSquare, Radio, X } from "lucide-react";
import {
  ActiveSlashCommand,
  CharacterRecord,
  ComposerTrayId,
  DecomposedUserMessage,
  TurnNodeRecord,
} from "../../../types";
import { GM_MENTION_CATEGORIES } from "../../../utils/gmMentions";
import { isImeComposing } from "../../../utils/keyboard";
import type { MentionPickerItem, MentionPickerMode } from "../../../utils/mentions";
import { extractInlineNarratorLineAtCursor } from "../../../utils/proseGuidance";
import {
  findNextEnabledIndex,
  isExactZeroArgCommandText,
  type ActiveSlashHint,
  type SlashCommandAvailabilityContext,
  type SlashCommandSpec,
  type SlashPickerItem,
} from "../../../utils/slashCommands";
import { useMagicWand } from "../../../hooks/useMagicWand";
import { CharacterMentionPicker } from "../../CharacterMentionPicker";
import { MagicWandButton } from "../../MagicWandButton";
import { shouldEnterSubmitComposer } from "../chatHelpers";
import { GmMentionPopover } from "../GmMentionPopover";
import { SlashCommandIcon, SlashCommandPicker } from "../SlashCommandPicker";
import type {
  ChatComposerGmProps,
  ChatComposerProseGuidanceProps,
} from "./composerHelpers";
import {
  computeComposerTextareaHeight,
  formatGmComposerPlaceholder,
  getComposerPlaceholder,
  isCoarsePointerDevice,
  parseCssPixelValue,
} from "./composerHelpers";

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? React.useLayoutEffect : React.useEffect;

const DEFAULT_TEXTAREA_MIN_HEIGHT_PX = 48;
const DEFAULT_TEXTAREA_MAX_HEIGHT_PX = 220;

export interface ComposerInputAreaProps {
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  isGmActive: boolean;
  gmMode?: ChatComposerGmProps;
  hasWhispers: boolean;
  decomposedInput: DecomposedUserMessage;
  handleRemoveMentionChip: (charName: string) => void;
  proseGuidance?: ChatComposerProseGuidanceProps;
  mentionPickerOpen: boolean;
  setMentionPickerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  mentionQuery: string;
  mentionMode: MentionPickerMode;
  mentionCharacters?: CharacterRecord[];
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  mentionSelectedIndex: number;
  setMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  effectiveMentionItems: MentionPickerItem[];
  handleSelectMention: (char: CharacterRecord) => void;
  handleSelectNarratorFallback: () => void;
  slashPickerOpen: boolean;
  slashPickerStage: "command" | "subcommand" | "location";
  slashPickerItems: SlashPickerItem[];
  slashSelectedIndex: number;
  setSlashSelectedIndex?: React.Dispatch<React.SetStateAction<number>>;
  onSelectSlashItem?: (item: SlashPickerItem) => void;
  onDismissSlashPicker?: () => void;
  activeSlashSpec: SlashCommandSpec | null;
  activeSlash: ActiveSlashCommand | null;
  onClearActiveSlash?: () => void;
  onBackspaceSlashPill?: () => void;
  slashSyntaxHint: ActiveSlashHint | null;
  effectiveSlashAvailability: SlashCommandAvailabilityContext;
  editingTurn: TurnNodeRecord | null;
  totalStagedOptionsCount: number;
  presentCharactersCount: number;
  activeLocationName?: string;
  characterName: string;
  inputText: string;
  setInputText: React.Dispatch<React.SetStateAction<string>>;
  onComposerInputChange?: (value: string, cursorPos: number) => void;
  onComposerCursorChange?: (cursorPos: number) => void;
  checkAndTriggerMention: (newText: string, cursorOffset?: number) => void;
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  handleCancelEdit: () => void;
  handleSend: (e: React.FormEvent) => void;
  magicWand: ReturnType<typeof useMagicWand>;
  slashHardError: string | null;
  partySlashWarning: string | null;
  choiceSlashWarning: string | null;
}

export const ComposerInputArea: React.FC<ComposerInputAreaProps> = ({
  textareaRef,
  isGmActive,
  gmMode,
  hasWhispers,
  decomposedInput,
  handleRemoveMentionChip,
  proseGuidance,
  mentionPickerOpen,
  setMentionPickerOpen,
  mentionQuery,
  mentionMode,
  mentionCharacters,
  allCampaignCharacters,
  presentCharacterIds,
  mentionSelectedIndex,
  setMentionSelectedIndex,
  effectiveMentionItems,
  handleSelectMention,
  handleSelectNarratorFallback,
  slashPickerOpen,
  slashPickerStage,
  slashPickerItems,
  slashSelectedIndex,
  setSlashSelectedIndex,
  onSelectSlashItem,
  onDismissSlashPicker,
  activeSlashSpec,
  activeSlash,
  onClearActiveSlash,
  onBackspaceSlashPill,
  slashSyntaxHint,
  effectiveSlashAvailability,
  editingTurn,
  totalStagedOptionsCount,
  presentCharactersCount,
  activeLocationName,
  characterName,
  inputText,
  setInputText,
  onComposerInputChange,
  onComposerCursorChange,
  checkAndTriggerMention,
  activeTray,
  setActiveTray,
  handleCancelEdit,
  handleSend,
  magicWand,
  slashHardError,
  partySlashWarning,
  choiceSlashWarning,
}) => {
  const activeDraftText = isGmActive ? (gmMode?.draftText ?? "") : inputText;

  const syncTextareaHeight = React.useCallback(() => {
    const el = textareaRef.current;
    if (!el || typeof window === "undefined") return;

    const prevScrollTop = el.scrollTop;
    const isFocusedAtEnd =
      typeof document !== "undefined" &&
      document.activeElement === el &&
      el.selectionStart === el.value.length &&
      el.selectionEnd === el.value.length;

    const computed = window.getComputedStyle(el);
    const minHeightPx = parseCssPixelValue(
      computed.minHeight,
      DEFAULT_TEXTAREA_MIN_HEIGHT_PX
    );
    const maxHeightPx = parseCssPixelValue(
      computed.maxHeight,
      DEFAULT_TEXTAREA_MAX_HEIGHT_PX
    );

    el.style.height = "auto";
    const { heightPx, isOverflowing } = computeComposerTextareaHeight(
      el.scrollHeight,
      minHeightPx,
      maxHeightPx
    );
    el.style.height = `${heightPx}px`;
    el.style.overflowY = isOverflowing ? "auto" : "hidden";

    if (isOverflowing) {
      if (isFocusedAtEnd) {
        el.scrollTop = el.scrollHeight;
      } else {
        el.scrollTop = prevScrollTop;
      }
    }
  }, [textareaRef]);

  useIsomorphicLayoutEffect(() => {
    syncTextareaHeight();
  }, [syncTextareaHeight, activeDraftText, isGmActive, activeSlash]);

  React.useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const vv = window.visualViewport;
    window.addEventListener("resize", syncTextareaHeight);
    vv?.addEventListener("resize", syncTextareaHeight);
    return () => {
      window.removeEventListener("resize", syncTextareaHeight);
      vv?.removeEventListener("resize", syncTextareaHeight);
    };
  }, [syncTextareaHeight]);

  const handleGmKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (!gmMode || isImeComposing(e)) return;
    if (gmMode.mentionPopoverOpen && gmMode.mentionTrigger) {
      const isBrowse = gmMode.mentionTrigger.mode === "browse";
      const listLen = isBrowse
        ? GM_MENTION_CATEGORIES.length
        : gmMode.mentionItems.length;

      if (e.key === "ArrowDown" && listLen > 0) {
        e.preventDefault();
        gmMode.onHoverMentionIndex((gmMode.mentionSelectedIndex + 1) % listLen);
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
      e.currentTarget.selectionStart === e.currentTarget.selectionEnd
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

    if (
      e.key === "Enter" &&
      (e.shiftKey || isCoarsePointerDevice()) &&
      proseGuidance
    ) {
      const cursorPos = e.currentTarget.selectionStart ?? inputText.length;
      const extracted = extractInlineNarratorLineAtCursor(inputText, cursorPos);
      if (extracted.extracted) {
        e.preventDefault();
        const status = proseGuidance.onStageInlineLine(extracted.extracted);
        if (status !== "limit_reached") {
          if (onComposerInputChange) {
            onComposerInputChange(extracted.nextText, extracted.nextCursorPos);
          } else {
            setInputText(extracted.nextText);
            checkAndTriggerMention(extracted.nextText, extracted.nextCursorPos);
          }
          if (typeof window !== "undefined") {
            window.requestAnimationFrame(() => {
              textareaRef.current?.setSelectionRange(
                extracted.nextCursorPos,
                extracted.nextCursorPos
              );
            });
          }
        }
        return;
      }
    }
    if (shouldEnterSubmitComposer(e, isCoarsePointerDevice())) {
      e.preventDefault();
      gmMode.onSend();
    }
  };

  const handleStoryKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (isImeComposing(e)) return;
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
          isExactZeroArgCommandText(inputText, effectiveSlashAvailability) !==
            null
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
    if (
      e.key === "Enter" &&
      (e.shiftKey || isCoarsePointerDevice()) &&
      proseGuidance
    ) {
      const cursorPos = e.currentTarget.selectionStart ?? inputText.length;
      const extracted = extractInlineNarratorLineAtCursor(inputText, cursorPos);
      if (extracted.extracted) {
        e.preventDefault();
        const status = proseGuidance.onStageInlineLine(extracted.extracted);
        if (status !== "limit_reached") {
          if (onComposerInputChange) {
            onComposerInputChange(extracted.nextText, extracted.nextCursorPos);
          } else {
            setInputText(extracted.nextText);
            checkAndTriggerMention(extracted.nextText, extracted.nextCursorPos);
          }
          if (typeof window !== "undefined") {
            window.requestAnimationFrame(() => {
              textareaRef.current?.setSelectionRange(
                extracted.nextCursorPos,
                extracted.nextCursorPos
              );
            });
          }
        }
        return;
      }
    }
    if (shouldEnterSubmitComposer(e, isCoarsePointerDevice())) {
      e.preventDefault();
      handleSend(e);
    }
  };

  return (
    <>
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

      {!isGmActive && hasWhispers && (
        <div className="composer-mention-chips-strip">
          <span className="composer-mention-chips-label">
            Targeted Whispers:
          </span>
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
                rows={1}
                className="composer-textarea composer-textarea--gm"
                placeholder={formatGmComposerPlaceholder()}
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
                      e.currentTarget.selectionStart ?? gmMode.draftText.length;
                    gmMode.onDraftCursorChange(cursor);
                  }
                }}
                onKeyDown={handleGmKeyDown}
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
                  data-target-location-id={
                    activeSlash.targetLocationId ?? undefined
                  }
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
                  {activeSlash.targetLocationId &&
                    activeSlash.targetLocationBreadcrumb && (
                      <span className="composer-slash-subpill">
                        {activeSlash.targetLocationBreadcrumb}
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
                rows={1}
                className={
                  activeSlashSpec
                    ? "composer-textarea composer-textarea--with-pill"
                    : "composer-textarea"
                }
                placeholder={getComposerPlaceholder({
                  hasActiveSlashSpec: Boolean(activeSlashSpec),
                  slashSyntaxHint,
                  editingTurn,
                  totalStagedOptionsCount,
                  presentCharactersCount,
                  activeLocationName,
                  characterName,
                })}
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
                  if (
                    ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)
                  ) {
                    const cursor =
                      e.currentTarget.selectionStart ?? inputText.length;
                    if (onComposerCursorChange) {
                      onComposerCursorChange(cursor);
                    } else {
                      checkAndTriggerMention(inputText, cursor);
                    }
                  }
                }}
                onKeyDown={handleStoryKeyDown}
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
        ) : proseGuidance?.notice && activeTray !== "prose_guidance" ? (
          <div className="prose-guidance-notice" role="status">
            <span>{proseGuidance.notice}</span>
            <button
              type="button"
              className="btn"
              style={{ marginLeft: 8, padding: "0 4px", border: "none" }}
              aria-label="Dismiss prose guidance notice"
              onClick={proseGuidance.onDismissNotice}
            >
              <X size={11} />
            </button>
          </div>
        ) : slashSyntaxHint?.showStrip ? (
          <div className="composer-slash-hint">
            <code>{slashSyntaxHint.syntax}</code>
            <span className="composer-slash-hint-example">
              e.g. {slashSyntaxHint.example}
            </span>
          </div>
        ) : null)}
    </>
  );
};
