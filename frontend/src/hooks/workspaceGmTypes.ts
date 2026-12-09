import type React from "react";
import type {
  AppSettings,
  ProfileModelSettingsResponse,
  UserProfile,
  WorkspaceGmActiveContext,
  WorkspaceGmActiveContextKind,
  WorkspaceGmAvailability,
  WorkspaceGmMentionCandidate,
  WorkspaceGmMentionCategory,
  WorkspaceGmMentionRef,
  WorkspaceGmMessage,
  WorkspaceGmProposal,
  WorkspaceGmSourceRef,
  WorkspaceGmStatusResponse,
} from "../types";
import type { GmFailedPrompt } from "../utils/gmErrorHelpers";
import type { WorkspaceGmMentionTrigger } from "../utils/workspaceGmHelpers";

export interface UseWorkspaceGmOptions {
  currentUser: UserProfile | null;
  profileModels: ProfileModelSettingsResponse | null;
  appSettings: AppSettings | null;
  allowUserProviders: boolean;
}

export interface UseWorkspaceGmReturn {
  isOpen: boolean;
  isExpanded: boolean;
  activeContext: WorkspaceGmActiveContext | null;
  messages: WorkspaceGmMessage[];
  status: WorkspaceGmStatusResponse | null;
  availability: WorkspaceGmAvailability;
  isLoading: boolean;
  isStreaming: boolean;
  streamingText: string;
  streamingSources: WorkspaceGmSourceRef[];
  streamingProposals: WorkspaceGmProposal[];
  toolStatus: string | null;
  toolNotice: string | null;
  error: string | null;
  failedPrompt: GmFailedPrompt<WorkspaceGmMentionRef> | null;
  clearConfirm: boolean;
  isClearing: boolean;
  copiedId: string | null;
  expandedSources: Record<string, boolean>;
  draftText: string;
  pinnedMentions: WorkspaceGmMentionRef[];
  mentionTrigger: WorkspaceGmMentionTrigger | null;
  mentionPopoverOpen: boolean;
  mentionItems: WorkspaceGmMentionCandidate[];
  mentionLoading: boolean;
  mentionSelectedIndex: number;
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  openDrawer: (context?: WorkspaceGmActiveContext | null) => void;
  closeDrawer: () => void;
  toggleDrawer: (context?: WorkspaceGmActiveContext | null) => void;
  toggleExpanded: () => void;
  setActiveContext: (context: WorkspaceGmActiveContext | null) => void;
  clearActiveContext: () => void;
  clearActiveContextIfMatch: (
    kind: WorkspaceGmActiveContextKind,
    id?: string
  ) => void;
  remapActiveContextId: (
    kind: WorkspaceGmActiveContextKind,
    oldId: string,
    newId: string,
    newLabel?: string
  ) => void;
  replaceMessageProposal: (
    messageId: string,
    updatedProposal: WorkspaceGmProposal
  ) => void;
  refreshStatus: (probe?: boolean) => Promise<void>;
  sendMessage: (
    overrideText?: string,
    overrideMentions?: WorkspaceGmMentionRef[]
  ) => Promise<void>;
  stopStreaming: () => void;
  handleClearChat: () => Promise<void>;
  copyMessage: (id: string, content: string) => void;
  toggleSources: (id: string) => void;
  resetLocalHistory: () => void;
  dismissError: () => void;
  retryFailedMessage: () => void;
  restoreFailedMessageToDraft: () => void;
  dismissToolNotice: () => void;
  setMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  handleDraftChange: (nextText: string, cursorPos: number) => void;
  handleDraftCursorChange: (cursorPos: number) => void;
  handleSelectCategory: (category: WorkspaceGmMentionCategory) => void;
  handleSelectCandidate: (candidate: WorkspaceGmMentionCandidate) => void;
  handlePopCategoryToBrowse: () => boolean;
  dismissMentionPopover: () => void;
  handleRemovePinnedMention: (ref: WorkspaceGmMentionRef) => void;
  insertAtTrigger: () => void;
}
