import type React from "react";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  GmChapterProposal,
  GmCharacterProposalDraft,
  GmChatMessage,
  GmMentionCandidate,
  GmMentionCategory,
  GmMentionRef,
  GmModelOverride,
  GmModelRole,
  GmMovementPlanProposalDraft,
  GmSourceRef,
  GmSpatialAccessProposalDraft,
  GmStreamChapterModelHintEvent,
  WorldLoreNodeDraft,
} from "../types";
import type { GmMentionTrigger } from "../utils/gmMentions";

export interface GmModelMeta {
  role: GmModelRole;
  modelName: string;
  temperature: number;
  maxTokens: number;
  toolsEnabled?: boolean;
  modelOverride?: GmModelOverride;
  chapterModelAvailable?: boolean;
  chapterModelName?: string;
  chapterModelContextSize?: number | null;
  chapterModelWarning?: string | null;
}

export interface PendingChapterSwitchMessage {
  text: string;
  mentions: GmMentionRef[];
  clearDraftOnSend: boolean;
}

export interface UseGmTalkOptions {
  campaignId: string;
  activeLeafTurnId: string | null;
  unlockLore: boolean;
  isCampaignStreaming: boolean;
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  dirtyChapterId?: string | null;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onChapterUpdated?: (chapter: CampaignChapterRecord) => void;
}

export interface UseGmTalkReturn {
  isOpen: boolean;
  isClosing: boolean;
  isExpanded: boolean;
  isModeActive: boolean;
  messages: GmChatMessage[];
  isLoading: boolean;
  isStreaming: boolean;
  streamingText: string;
  streamingSources: GmSourceRef[];
  toolStatus: string | null;
  toolNotice: string | null;
  error: string | null;
  clearConfirm: boolean;
  isClearing: boolean;
  copiedId: string | null;
  expandedSources: Record<string, boolean>;
  modelMeta: GmModelMeta | null;
  draftingMessageId: string | null;
  savingProposalId: string | null;
  proposalErrors: Record<string, string>;
  draftText: string;
  pinnedMentions: GmMentionRef[];
  mentionTrigger: GmMentionTrigger | null;
  mentionPopoverOpen: boolean;
  mentionItems: GmMentionCandidate[];
  mentionLoading: boolean;
  mentionSelectedIndex: number;
  open: (initialMessage?: string | null) => void;
  openWithChapter: (chapter: {
    id: string;
    chapter_number: number;
    title?: string;
  }) => void;
  minimize: () => void;
  toggle: () => void;
  toggleExpanded: () => void;
  dismissError: () => void;
  dismissToolNotice: () => void;
  modelOverride: GmModelOverride;
  showChapterSwitchPrompt: boolean;
  pendingChapterSwitch: PendingChapterSwitchMessage | null;
  chapterModelHint: GmStreamChapterModelHintEvent | null;
  toolsUnsupportedNotice: string | null;
  readOnlyChapterNotice: string | null;
  confirmUseChapterModel: () => Promise<void>;
  keepDefaultModel: () => Promise<void>;
  switchToChapterModel: () => void;
  switchBackToDefaultModel: () => void;
  dismissChapterModelHint: () => void;
  dismissToolsUnsupportedNotice: () => void;
  dismissReadOnlyChapterNotice: () => void;
  setMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  handleDraftChange: (nextText: string, cursorPos: number) => void;
  handleDraftCursorChange: (cursorPos: number) => void;
  handleSelectCategory: (category: GmMentionCategory) => void;
  handleSelectCandidate: (candidate: GmMentionCandidate) => void;
  handlePopCategoryToBrowse: () => boolean;
  dismissMentionPopover: () => void;
  handleRemovePinnedMention: (ref: GmMentionRef) => void;
  insertAtTrigger: () => void;
  sendMessage: (
    overrideText?: string,
    overrideMentions?: GmMentionRef[],
    explicitOverride?: GmModelOverride
  ) => Promise<void>;
  stopStreaming: () => void;
  handleClearChat: () => Promise<void>;
  copyMessage: (id: string, content: string) => void;
  toggleSources: (id: string) => void;
  draftCodexEntry: (messageId: string) => Promise<void>;
  confirmCodexProposal: (
    messageId: string,
    proposalId: string,
    draft: WorldLoreNodeDraft,
    replaceLoreId: string | null
  ) => Promise<void>;
  cancelCodexProposal: (messageId: string, proposalId: string) => Promise<void>;
  confirmMovementProposal: (
    messageId: string,
    proposalId: string,
    draft: GmMovementPlanProposalDraft
  ) => Promise<void>;
  cancelMovementProposal: (messageId: string, proposalId: string) => Promise<void>;
  confirmChapterProposal: (
    messageId: string,
    proposal: GmChapterProposal,
    selectedChangeIds: string[],
    editedValues: Record<string, string>
  ) => Promise<void>;
  cancelChapterProposal: (messageId: string, proposalId: string) => Promise<void>;
  confirmSpatialAccessProposal: (
    messageId: string,
    proposalId: string,
    draft: GmSpatialAccessProposalDraft
  ) => Promise<void>;
  cancelSpatialAccessProposal: (messageId: string, proposalId: string) => Promise<void>;
  confirmCharacterProposal: (
    messageId: string,
    proposalId: string,
    draft: GmCharacterProposalDraft
  ) => Promise<void>;
  cancelCharacterProposal: (messageId: string, proposalId: string) => Promise<void>;
}
