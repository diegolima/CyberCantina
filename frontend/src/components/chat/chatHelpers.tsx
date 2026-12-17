import React from "react";
import { DoorClosed, Eye, MessageSquare, Radio } from "lucide-react";
import type { UseCampaignLazyTurnsResult } from "../../hooks/useCampaignLazyTurns";
import type { ContextHealthTab } from "./ContextHealthModal";
import type {
  CampaignChapterRecord,
  CampaignRoutingMode,
  CampaignStateBundle,
  CampaignStreamError,
  CampaignTurnSendOptions,
  CampaignTurnSendOutcome,
  CampaignWorldSettingsPatch,
  CharacterRecord,
  CharacterWhisper,
  LiveStreamState,
  MechanicsTopicId,
  ModelProfile,
  ModelRoutingConfig,
  PendingGmChapterLaunch,
  Phase3TurnProgress,
  Phase4TurnProgress,
  TurnBookmarkUpdatePayload,
  TurnNodeRecord,
  WorldRecord,
} from "../../types";
import { decomposeClientUserMessage } from "../../utils/mentions";
import { isImeComposing, type KeyboardComposingLikeEvent } from "../../utils/keyboard";

export type { LiveStreamState };

export function getTierBadgeClass(tier?: string): string {
  switch (tier) {
    case "Critical Success":
      return "badge-dice-crit-success";
    case "Clean Success":
      return "badge-dice-clean-success";
    case "Simple Failure":
    case "Partial Success":
      return "badge-dice-simple-failure";
    case "Failure with Consequences":
    case "Failure with Consequence":
      return "badge-dice-consequence-failure";
    case "Critical Failure":
      return "badge-dice-crit-failure";
    default:
      return "";
  }
}

export interface ChatStageProps {
  bundle: CampaignStateBundle;
  world?: WorldRecord | null;
  character: CharacterRecord | null;
  pendingLocationOverrideId?: string | null;
  isStreaming: boolean;
  isPhase4Running?: boolean;
  phase3Progress?: Phase3TurnProgress | null;
  phase4ProgressByTurn?: Record<string, Phase4TurnProgress>;
  liveStream: LiveStreamState | null;
  streamError?: CampaignStreamError | string | null;
  onDismissStreamError?: () => void;
  onStopTurn?: () => void;
  onOpenSettings?: () => void;
  onRetryPhase5?: (turnId: string) => Promise<void> | void;
  onSendTurn: (
    opts: CampaignTurnSendOptions
  ) => Promise<CampaignTurnSendOutcome> | void;
  onCheckoutTurn: (turnId: string) => Promise<void> | void;
  onDeleteLastTurn?: () => Promise<void> | void;
  scrollTargetTurn?: { turnId: string; nonce: number; highlight?: boolean } | null;
  focusComposerNonce?: number;
  onOpenStoryTimelines?: () => void;
  showSidebarToggle?: boolean;
  isSidebarOpen?: boolean;
  onToggleSidebar?: () => void;
  isInspectorOpen?: boolean;
  onToggleInspector?: () => void;
  hasInspectorAttention?: boolean;
  isMobileLayout?: boolean;
  onUpdateTurnBookmark?: (
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ) => Promise<TurnNodeRecord | null | void>;
  onSummarizeTurnForBookmark?: (
    turnId: string,
    signal?: AbortSignal
  ) => Promise<string>;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onOpenCodex?: () => void;
  onOpenPartyModal?: () => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  onOpenChapterInStory?: (chapterId: string) => void;
  onRequestCloseChapter?: (turn: TurnNodeRecord) => void;
  dirtyChapterId?: string | null;
  pendingGmChapterLaunch?: PendingGmChapterLaunch | null;
  onConsumeGmChapterLaunch?: () => void;
  onChapterUpdated?: (chapter: CampaignChapterRecord) => void;
  lazyTurns?: UseCampaignLazyTurnsResult;
  contextHealthRequest?: { tab: ContextHealthTab; nonce: number } | null;
  memoryConfig?: { working_memory_turns: number; episodic_chunk_size: number };
  actorProfile?: ModelProfile | null;
  routingConfig?: ModelRoutingConfig | null;
  onUpdateCampaignRoutingMode?: (
    mode: CampaignRoutingMode,
    pinnedRuleId?: string | null
  ) => Promise<void> | void;
  onPatchCampaignWorldSettings?: (
    patch: CampaignWorldSettingsPatch
  ) => Promise<void> | void;
  onEditingTurnChange?: (isEditing: boolean) => void;
}

export function normalizeCampaignStreamError(
  err: CampaignStreamError | string | null | undefined
): CampaignStreamError | null {
  if (!err) return null;
  if (typeof err === "string") {
    return {
      kind: "turn_pre_save",
      message: err,
      retryable: false,
      failedTurnOpts: null,
    };
  }
  return err;
}

/**
 * Resolve the effective banner error from either live `streamError` state or a
 * persisted `phase5_pending` active leaf turn loaded from disk/reload.
 */
export function resolveEffectiveTurnError(
  streamError: CampaignStreamError | string | null | undefined,
  activeBranchTurns: readonly TurnNodeRecord[],
  activeLeafTurnId: string | null | undefined,
  isBusy: boolean
): { error: CampaignStreamError | null; isPersistedPending: boolean } {
  const normalized = normalizeCampaignStreamError(streamError);
  if (normalized) {
    return { error: normalized, isPersistedPending: false };
  }
  if (isBusy || activeBranchTurns.length === 0) {
    return { error: null, isPersistedPending: false };
  }
  const leafTurn = activeBranchTurns[activeBranchTurns.length - 1];
  if (
    leafTurn &&
    (!activeLeafTurnId || leafTurn.id === activeLeafTurnId) &&
    leafTurn.telemetry?.phase5_pending === true
  ) {
    return {
      error: {
        kind: "turn_post_save",
        message:
          "This turn's prose was saved, but post-turn state synchronization did not complete. Retry State Sync before continuing.",
        retryable: true,
        failedTurnId: leafTurn.id,
      },
      isPersistedPending: true,
    };
  }
  return { error: null, isPersistedPending: false };
}

/**
 * True when the turn feed is scrolled noticeably above the bottom edge so a
 * floating "Jump to latest" pill should be surfaced.
 */
export function isTurnFeedScrolledAwayFromBottom(
  metrics: { scrollHeight: number; scrollTop: number; clientHeight: number },
  thresholdPx = 140
): boolean {
  const distanceFromBottom =
    metrics.scrollHeight - (metrics.scrollTop + metrics.clientHeight);
  return distanceFromBottom > thresholdPx;
}

/**
 * Decide whether an `Enter` keydown inside a composer textarea should submit
 * immediately or insert a newline. On touch/coarse-pointer devices lacking
 * Shift+Enter, `Enter` inserts a newline and sending uses the Send / Ask GM button.
 */
export function shouldEnterSubmitComposer(
  e: { key: string; shiftKey: boolean; ctrlKey?: boolean; metaKey?: boolean } & KeyboardComposingLikeEvent,
  isCoarsePointer: boolean
): boolean {
  if (isImeComposing(e)) return false;
  if (e.key !== "Enter") return false;
  if (isCoarsePointer) return Boolean(e.ctrlKey || e.metaKey);
  return !e.shiftKey;
}

export function renderFormattedProse(text: string): React.ReactNode {
  const parts = text.split(/(\*[^*]+\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={idx}>{part.slice(1, -1)}</em>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export function renderUserMessageBubble(
  message: string,
  allCampaignCharacters: CharacterRecord[],
  presentCharacterIds: string[],
  turnWhispers?: CharacterWhisper[],
  options?: {
    allowRemote?: boolean;
    thresholdCharacterIds?: ReadonlySet<string> | readonly string[];
  }
): React.ReactNode {
    const decomposed = decomposeClientUserMessage(
      message,
      allCampaignCharacters,
      presentCharacterIds,
      {
        allowRemote: options?.allowRemote ?? true,
        thresholdCharacterIds: options?.thresholdCharacterIds,
      }
    );
    const whispers =
      turnWhispers && turnWhispers.length > 0
        ? turnWhispers
        : decomposed.whispers;
    const publicText = decomposed.public_text.trim();
    const hadNarratorGuidance = Boolean(
      decomposed.prose_guidance ||
        (decomposed.narrator_lines && decomposed.narrator_lines.length > 0)
    );

    if (!whispers || whispers.length === 0) {
      if (hadNarratorGuidance && !publicText) {
        return null;
      }
      return (
        <div className="user-bubble">
          {hadNarratorGuidance ? publicText : message}
        </div>
      );
    }

    return (
      <div className="user-message-container">
        {publicText && (
          <div className="user-bubble user-bubble-shared">{publicText}</div>
        )}
        <div className="whispers-list">
          {whispers.map((w, wIdx) => {
            const isPresent = w.target_scope === "local";
            const threshIds = options?.thresholdCharacterIds;
            const isThreshold =
              !isPresent &&
              Boolean(
                threshIds &&
                  (threshIds instanceof Set
                    ? threshIds.has(w.character_id)
                    : (threshIds as readonly string[]).includes(w.character_id))
              );
            return (
              <div key={w.character_id || wIdx} className="user-whisper-card">
                <div className="whisper-card-header">
                  <div className="whisper-target-info">
                    <span className="whisper-target-chip">
                      @{w.character_name}
                    </span>
                    {isPresent ? (
                      <span className="mention-badge-present">
                        <span className="presence-dot emerald" />
                        In Location
                      </span>
                    ) : isThreshold ? (
                      <span className="mention-badge-threshold">
                        <DoorClosed size={10} />
                        Threshold
                      </span>
                    ) : (
                      <span className="mention-badge-remote">
                        <Radio size={10} />
                        Comms
                      </span>
                    )}
                  </div>
                </div>
                <div className="whisper-card-body">
                  {w.speech_parts.map((speech, sIdx) => (
                    <div key={`sp-${sIdx}`} className="whisper-speech-line">
                      <MessageSquare
                        size={12}
                        className="whisper-icon-speech"
                      />
                      <span className="whisper-speech-text">
                        "{speech}"
                      </span>
                    </div>
                  ))}
                  {w.sensory_parts.map((sens, senIdx) => (
                    <div key={`sens-${senIdx}`} className="whisper-sensory-line">
                      <Eye size={12} className="whisper-icon-sensory" />
                      <span className="whisper-sensory-text">{sens}</span>
                    </div>
                  ))}
                  {w.speech_parts.length === 0 &&
                    w.sensory_parts.length === 0 && (
                      <div className="whisper-fallback-line">
                        {w.raw_lines.join("\n")}
                      </div>
                    )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  };
