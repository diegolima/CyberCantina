import React, { useEffect, useRef } from "react";
import {
  AlertTriangle,
  AtSign,
  Check,
  ChevronDown,
  ChevronsRight,
  Compass,
  Copy,
  Info,
  Loader2,
  Pencil,
  RefreshCw,
  Send,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { useModalDialog } from "../../hooks/useModalDialog";
import type {
  MechanicsTopicId,
  WorkspaceGmActiveContext,
  WorkspaceGmMentionCandidate,
  WorkspaceGmMentionCategory,
  WorkspaceGmMentionRef,
  WorkspaceGmMessage,
  WorkspaceGmProposal,
  WorkspaceGmSourceRef,
  WorkspaceGmStatusResponse,
} from "../../types";
import { GM_NAME } from "../../utils/gmMentions";
import { isImeComposing } from "../../utils/keyboard";
import {
  WORKSPACE_GM_DEFAULT_WIDTH,
  WORKSPACE_GM_MAX_WIDTH,
  WORKSPACE_GM_MIN_WIDTH,
  WORKSPACE_GM_MENTION_CATEGORIES,
  type WorkspaceGmMentionTrigger,
} from "../../utils/workspaceGmHelpers";
import { GmMarkdown } from "../chat/GmMarkdown";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { getMechanicsArticle } from "../world/mechanics/mechanicsHelpers";
import { WorkspaceGmMentionPopover } from "./WorkspaceGmMentionPopover";
import { WorkspaceGmProposalCard } from "./WorkspaceGmProposalCard";

export interface WorkspaceGmDrawerProps {
  isOpen: boolean;
  isClosing?: boolean;
  isOverlay?: boolean;
  drawerWidth?: number;
  minWidth?: number;
  maxWidth?: number;
  isResizing?: boolean;
  onResizePointerDown?: (e: React.PointerEvent<HTMLDivElement>) => void;
  onResizeDoubleClick?: () => void;
  onResizeKeyDown?: (e: React.KeyboardEvent<HTMLDivElement>) => void;
  activeContext: WorkspaceGmActiveContext | null;
  messages: WorkspaceGmMessage[];
  status: WorkspaceGmStatusResponse | null;
  isLoading: boolean;
  isStreaming: boolean;
  streamingText: string;
  streamingSources: WorkspaceGmSourceRef[];
  streamingProposals?: WorkspaceGmProposal[];
  toolStatus: string | null;
  busyProposalIds?: Record<string, "apply" | "dismiss">;
  proposalErrors?: Record<string, string>;
  onApplyProposal?: (
    messageId: string,
    proposal: WorkspaceGmProposal,
    selectedChangeIds: string[],
    editedValuesMap: Record<string, unknown>
  ) => void;
  onDismissProposal?: (messageId: string, proposalId: string) => void;
  onClearProposalError?: (proposalId: string) => void;
  toolNotice: string | null;
  error: string | null;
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
  onClose: () => void;
  onClearActiveContext: () => void;
  onClearChat: () => void;
  onCopyMessage: (id: string, content: string) => void;
  onToggleSources: (id: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  onDismissToolNotice: () => void;
  onDismissError: () => void;
  canRetryFailedMessage?: boolean;
  onRetryFailedMessage?: () => void;
  onEditFailedMessage?: () => void;
  onSendMessage: () => void;
  onStopStreaming: () => void;
  onDraftChange: (nextText: string, cursorPos: number) => void;
  onDraftCursorChange: (cursorPos: number) => void;
  onSelectCategory: (category: WorkspaceGmMentionCategory) => void;
  onSelectCandidate: (candidate: WorkspaceGmMentionCandidate) => void;
  onPopCategoryToBrowse: () => boolean;
  onDismissMentionPopover: () => void;
  onSetMentionSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  onRemovePinnedMention: (ref: WorkspaceGmMentionRef) => void;
  onInsertAtTrigger: () => void;
}

export const WorkspaceGmDrawer: React.FC<WorkspaceGmDrawerProps> = ({
  isOpen,
  isClosing = false,
  isOverlay = false,
  drawerWidth = WORKSPACE_GM_DEFAULT_WIDTH,
  minWidth = WORKSPACE_GM_MIN_WIDTH,
  maxWidth = WORKSPACE_GM_MAX_WIDTH,
  isResizing = false,
  onResizePointerDown,
  onResizeDoubleClick,
  onResizeKeyDown,
  activeContext,
  messages,
  status,
  isLoading,
  isStreaming,
  streamingText,
  streamingSources,
  streamingProposals = [],
  toolStatus,
  busyProposalIds = {},
  proposalErrors = {},
  onApplyProposal,
  onDismissProposal,
  onClearProposalError,
  toolNotice,
  error,
  clearConfirm,
  isClearing,
  copiedId,
  expandedSources,
  draftText,
  pinnedMentions,
  mentionTrigger,
  mentionPopoverOpen,
  mentionItems,
  mentionLoading,
  mentionSelectedIndex,
  textareaRef,
  onClose,
  onClearActiveContext,
  onClearChat,
  onCopyMessage,
  onToggleSources,
  onOpenMechanicsHelp,
  onDismissToolNotice,
  onDismissError,
  canRetryFailedMessage = false,
  onRetryFailedMessage,
  onEditFailedMessage,
  onSendMessage,
  onStopStreaming,
  onDraftChange,
  onDraftCursorChange,
  onSelectCategory,
  onSelectCandidate,
  onPopCategoryToBrowse,
  onDismissMentionPopover,
  onSetMentionSelectedIndex,
  onRemovePinnedMention,
  onInsertAtTrigger,
}) => {
  const drawerRef = useRef<HTMLElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useModalDialog({
    isOpen: isOpen && !isClosing,
    onClose,
    companion: true,
    dialogRef: drawerRef,
  });

  useEffect(() => {
    if (!isOpen) return;
    const el = messagesEndRef.current;
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [isOpen, messages.length, streamingText, isStreaming, error]);

  if (!isOpen) {
    return null;
  }

  const toolsEnabled = Boolean(status?.gm_tools_enabled);
  const isAdvisoryMode = Boolean(status && !toolsEnabled);

  const renderSourceChip = (src: WorkspaceGmSourceRef, idx: number) => {
    const key = `${src.kind}:${src.id}:${idx}`;
    const isClickableMechanic =
      src.kind === "mechanic" &&
      Boolean(onOpenMechanicsHelp) &&
      Boolean(getMechanicsArticle(src.id as MechanicsTopicId));
    if (isClickableMechanic && onOpenMechanicsHelp) {
      return (
        <button
          key={key}
          type="button"
          className="gm-source-chip gm-source-chip--interactive"
          onClick={() => onOpenMechanicsHelp(src.id as MechanicsTopicId)}
          title={`Open ${src.label} in Game Mechanics`}
        >
          {src.kind}: {src.label}
        </button>
      );
    }
    return (
      <span key={key} className="gm-source-chip">
        {src.kind}: {src.label}
      </span>
    );
  };

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (isImeComposing(e)) return;
    if (mentionPopoverOpen && mentionTrigger) {
      const listLen =
        mentionTrigger.mode === "browse"
          ? WORKSPACE_GM_MENTION_CATEGORIES.length
          : mentionItems.length;
      if (e.key === "ArrowDown" && listLen > 0) {
        e.preventDefault();
        onSetMentionSelectedIndex((i) => (i + 1) % listLen);
        return;
      }
      if (e.key === "ArrowUp" && listLen > 0) {
        e.preventDefault();
        onSetMentionSelectedIndex((i) => (i - 1 + listLen) % listLen);
        return;
      }
      if (e.key === "Enter" && !e.shiftKey && listLen > 0) {
        e.preventDefault();
        if (mentionTrigger.mode === "browse") {
          const cat = WORKSPACE_GM_MENTION_CATEGORIES[mentionSelectedIndex];
          if (cat) onSelectCategory(cat.id);
        } else {
          const cand = mentionItems[mentionSelectedIndex];
          if (cand) onSelectCandidate(cand);
        }
        return;
      }
      if (e.key === "Backspace" && onPopCategoryToBrowse()) {
        e.preventDefault();
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onDismissMentionPopover();
        return;
      }
    }

    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSendMessage();
    }
  };

  const drawerClasses = [
    "wgm-drawer",
    isClosing ? "wgm-drawer--closing" : "",
    isResizing ? "wgm-drawer--resizing" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <aside
      ref={drawerRef}
      tabIndex={-1}
      data-workspace-gm-drawer="true"
      className={drawerClasses}
      role="complementary"
      aria-label={`${GM_NAME} — Workspace`}
    >
      {!isOverlay && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize Workspace Neuromancer drawer"
          aria-valuemin={minWidth}
          aria-valuemax={maxWidth}
          aria-valuenow={drawerWidth}
          tabIndex={0}
          className={`wgm-resize-handle ${isResizing ? "wgm-resize-handle--active" : ""}`}
          title="Drag to resize · Double-click to reset/snap"
          onPointerDown={onResizePointerDown}
          onDoubleClick={onResizeDoubleClick}
          onKeyDown={onResizeKeyDown}
        >
          <span className="wgm-resize-grip" aria-hidden="true" />
        </div>
      )}
      <div className="wgm-header">
        <div className="wgm-header-top">
          <div className="gm-talk-header-title">
            <Compass size={16} color="var(--accent-violet)" />
            <div className="gm-talk-header-meta">
              <strong>{GM_NAME} · Workspace</strong>
              <span>Out-of-campaign assistant</span>
            </div>
          </div>

          <div className="gm-talk-header-actions">
            {status?.gm_model_name && (
              <span
                className="gm-model-pill"
                title={`Role: ${status.gm_model_role} · Temp ${status.gm_temperature} · Max ${status.gm_max_tokens} tok`}
              >
                {status.gm_model_role === "clerk" ? "Clerk" : "Primary"} ·{" "}
                {status.gm_model_name}
                {toolsEnabled ? " · Tools" : " · Read-Only"}
              </span>
            )}

            <MechanicsHelpButton
              topicId="gm-neuromancer"
              label="Workspace Neuromancer"
              onOpenHelp={onOpenMechanicsHelp}
            />

            <button
              type="button"
              className={`btn gm-clear-btn ${clearConfirm ? "gm-clear-btn--confirm" : ""}`}
              disabled={isStreaming || isClearing || messages.length === 0}
              onClick={onClearChat}
              aria-label={clearConfirm ? "Confirm Clear Workspace Chat" : "Clear Workspace Chat"}
              title="Clear Workspace Neuromancer chat history"
            >
              <Trash2 size={12} />
              {isClearing ? (
                <span>Clearing…</span>
              ) : clearConfirm ? (
                <span>Confirm?</span>
              ) : (
                <span className="gm-clear-btn-label">Clear</span>
              )}
            </button>

            <button
              type="button"
              className="btn gm-slideout-icon-btn"
              onClick={onClose}
              aria-label={
                isOverlay
                  ? "Close Workspace Neuromancer"
                  : "Retract Workspace Neuromancer"
              }
              title={
                isOverlay
                  ? "Close (Esc)"
                  : "Retract drawer (Esc · Alt+Shift+N)"
              }
            >
              {isOverlay ? <X size={14} /> : <ChevronsRight size={15} />}
            </button>
          </div>
        </div>

        {activeContext && (
          <div className="wgm-context-bar">
            <span className="wgm-context-pill">
              <strong>Pinned:</strong> {activeContext.label}
              <span className="wgm-context-kind">
                (
                {activeContext.kind === "character" && activeContext.world_name
                  ? `World Cast · ${activeContext.world_name}`
                  : activeContext.kind}
                )
              </span>
              <button
                type="button"
                className="wgm-context-clear-btn"
                onClick={onClearActiveContext}
                aria-label="Clear pinned context"
                title="Unpin context"
              >
                <X size={11} />
              </button>
            </span>
          </div>
        )}
      </div>

      {isAdvisoryMode && (
        <div className="wgm-advisory-banner" role="status">
          <Info size={13} />
          <span>
            Read-Only Advisory Mode — enable <strong>GM Agentic Tools</strong> in
            Profile/Admin on a tool-capable model for live library lookups.
          </span>
        </div>
      )}

      {toolNotice && (
        <div className="gm-tool-notice-banner" role="status">
          <Info size={13} />
          <span>{toolNotice}</span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onDismissToolNotice}
            aria-label="Dismiss tool notice"
          >
            <X size={12} />
          </button>
        </div>
      )}

      <div className="gm-talk-messages wgm-messages">
        {isLoading && messages.length === 0 ? (
          <div className="gm-talk-loading">
            <Loader2 size={16} className="spinning" />
            <span>Loading Workspace Neuromancer…</span>
          </div>
        ) : (
          <>
            {messages.length === 0 && !isStreaming && (
              <div className="gm-greeting-card">
                <div className="gm-message-role-row">
                  <Compass size={13} color="var(--accent-violet)" />
                  <strong>{GM_NAME}</strong>
                  <span className="gm-message-role-badge">Workspace</span>
                </div>
                <p className="gm-greeting-text">
                  Ask me to summarize or critique your saved Worlds, Characters,
                  Personas, or Notes, explain CyberCantina mechanics, or inspect
                  your active configuration.
                </p>
                <div className="gm-greeting-tips">
                  <span>
                    Type <code>@</code> to pin <strong>Worlds</strong>,{" "}
                    <strong>Characters</strong>, <strong>Personas</strong>,{" "}
                    <strong>Notes</strong>, <strong>Settings</strong>, or{" "}
                    <strong>Mechanics</strong>.
                  </span>
                  <button
                    type="button"
                    className="btn gm-try-at-btn"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={onInsertAtTrigger}
                  >
                    <AtSign size={12} />
                    <span>Browse @</span>
                  </button>
                </div>
              </div>
            )}

            {messages.map((msg) => {
              const isUser = msg.role === "user";
              const showSources = Boolean(expandedSources[msg.id]);
              return (
                <div
                  key={msg.id}
                  className={`gm-message-card ${
                    isUser ? "gm-message-card--user" : "gm-message-card--gm"
                  }`}
                >
                  <div className="gm-message-header">
                    <div className="gm-message-role-row">
                      {!isUser && <Compass size={12} color="var(--accent-violet)" />}
                      <strong>{isUser ? "You" : GM_NAME}</strong>
                      {!isUser && (
                        <span className="gm-message-role-badge">Workspace</span>
                      )}
                    </div>
                    <div className="gm-message-actions">
                      <button
                        type="button"
                        className="gm-copy-btn"
                        onClick={() => onCopyMessage(msg.id, msg.content)}
                        title={isUser ? "Copy message" : "Copy reply"}
                        aria-label={isUser ? "Copy sent message" : "Copy Neuromancer reply"}
                      >
                        {copiedId === msg.id ? <Check size={12} /> : <Copy size={12} />}
                      </button>
                    </div>
                  </div>

                  {isUser && msg.mentions.length > 0 && (
                    <div className="gm-msg-mentions">
                      {msg.mentions.map((ref) => (
                        <span
                          key={`${ref.kind}:${ref.id}`}
                          className="gm-msg-mention-pill"
                        >
                          @{ref.label}
                        </span>
                      ))}
                    </div>
                  )}

                  {isUser ? (
                    <div className="gm-message-body">{msg.content}</div>
                  ) : (
                    <div className="gm-message-body gm-message-body--markdown">
                      <GmMarkdown content={msg.content} />
                    </div>
                  )}

                  {!isUser && (msg.proposals?.length ?? 0) > 0 && (
                    <div className="wgm-proposal-stack">
                      {msg.proposals.map((prop) => (
                        <WorkspaceGmProposalCard
                          key={prop.proposal_id}
                          messageId={msg.id}
                          proposal={prop}
                          busyAction={busyProposalIds[prop.proposal_id]}
                          errorMessage={proposalErrors[prop.proposal_id]}
                          onApply={onApplyProposal}
                          onDismiss={onDismissProposal}
                          onClearError={onClearProposalError}
                        />
                      ))}
                    </div>
                  )}

                  {!isUser && msg.sources.length > 0 && (
                    <div className="gm-sources-wrap">
                      <button
                        type="button"
                        className="gm-sources-toggle"
                        onClick={() => onToggleSources(msg.id)}
                      >
                        <ChevronDown
                          size={11}
                          className={showSources ? "gm-chevron-open" : ""}
                        />
                        <span>Sources used ({msg.sources.length})</span>
                      </button>
                      {showSources && (
                        <div className="gm-sources-list">
                          {msg.sources.map(renderSourceChip)}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}

            {isStreaming && (
              <div className="gm-message-card gm-message-card--gm gm-message-card--streaming">
                <div className="gm-message-header">
                  <div className="gm-message-role-row">
                    <Compass size={12} color="var(--accent-violet)" />
                    <strong>{GM_NAME}</strong>
                    <span className="gm-talk-streaming-dot" />
                  </div>
                </div>
                {toolStatus && (
                  <div className="gm-tool-status-pill">
                    <Loader2 size={11} className="spinning" />
                    <span>{toolStatus}</span>
                  </div>
                )}
                {streamingText ? (
                  <div className="gm-message-body gm-message-body--markdown">
                    <GmMarkdown content={streamingText} />
                  </div>
                ) : !toolStatus ? (
                  <div className="gm-message-body gm-streaming-placeholder">
                    Consulting workspace context…
                  </div>
                ) : null}
                {streamingProposals.length > 0 && (
                  <div className="wgm-proposal-stack">
                    {streamingProposals.map((prop) => (
                      <WorkspaceGmProposalCard
                        key={prop.proposal_id}
                        messageId="streaming"
                        proposal={prop}
                        isStreamingPreview
                      />
                    ))}
                  </div>
                )}
                {streamingSources.length > 0 && (
                  <div className="gm-sources-list gm-sources-list--streaming">
                    {streamingSources.map(renderSourceChip)}
                  </div>
                )}
              </div>
            )}

            {error && (
              <div className="gm-inline-error-card" role="alert">
                <div className="gm-inline-error-header">
                  <div className="gm-inline-error-title">
                    <AlertTriangle size={13} />
                    <strong>Request failed</strong>
                  </div>
                  <button
                    type="button"
                    className="gm-inline-error-dismiss"
                    onClick={onDismissError}
                    aria-label="Dismiss error"
                    title="Dismiss error"
                  >
                    <X size={13} />
                  </button>
                </div>
                <div className="gm-inline-error-body">{error}</div>
                {canRetryFailedMessage && (onRetryFailedMessage || onEditFailedMessage) && (
                  <div className="gm-inline-error-actions">
                    {onRetryFailedMessage && (
                      <button
                        type="button"
                        className="btn gm-inline-error-retry-btn"
                        disabled={isStreaming}
                        onClick={onRetryFailedMessage}
                      >
                        <RefreshCw size={12} />
                        <span>Retry</span>
                      </button>
                    )}
                    {onEditFailedMessage && (
                      <button
                        type="button"
                        className="btn gm-inline-error-edit-btn"
                        disabled={isStreaming}
                        onClick={onEditFailedMessage}
                      >
                        <Pencil size={12} />
                        <span>Edit in input</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </>
        )}
        <div ref={messagesEndRef} />
      </div>

      <div className="wgm-composer">
        {mentionPopoverOpen && mentionTrigger && (
          <WorkspaceGmMentionPopover
            trigger={mentionTrigger}
            items={mentionItems}
            loading={mentionLoading}
            selectedIndex={mentionSelectedIndex}
            onHoverIndex={onSetMentionSelectedIndex}
            onSelectCategory={onSelectCategory}
            onSelectCandidate={onSelectCandidate}
          />
        )}

        {pinnedMentions.length > 0 && (
          <div className="wgm-pinned-row">
            {pinnedMentions.map((ref) => (
              <span
                key={`${ref.kind}:${ref.id}`}
                className="gm-msg-mention-pill wgm-pinned-chip"
              >
                @{ref.label}
                <button
                  type="button"
                  className="wgm-pinned-remove"
                  onClick={() => onRemovePinnedMention(ref)}
                  aria-label={`Remove ${ref.label}`}
                >
                  <X size={10} />
                </button>
              </span>
            ))}
          </div>
        )}

        <div className="wgm-composer-box">
          <textarea
            ref={textareaRef}
            className="wgm-textarea"
            rows={2}
            value={draftText}
            placeholder="Ask Neuromancer about your library, mechanics, or settings… (@ to pin)"
            disabled={isStreaming}
            onChange={(e) =>
              onDraftChange(e.target.value, e.target.selectionStart ?? e.target.value.length)
            }
            onSelect={(e) =>
              onDraftCursorChange(
                e.currentTarget.selectionStart ?? e.currentTarget.value.length
              )
            }
            onKeyDown={handleTextareaKeyDown}
          />
          <div className="wgm-composer-actions">
            <button
              type="button"
              className="btn gm-browse-btn"
              disabled={isStreaming}
              onMouseDown={(e) => e.preventDefault()}
              onClick={onInsertAtTrigger}
              title="Browse @ mentions"
              aria-label="Browse @ mentions"
            >
              <AtSign size={13} />
            </button>

            {isStreaming ? (
              <button
                type="button"
                className="btn wgm-stop-btn"
                onClick={onStopStreaming}
                aria-label="Stop response"
                title="Stop generating"
              >
                <Square size={12} />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary wgm-send-btn"
                disabled={!draftText.trim()}
                onClick={onSendMessage}
                aria-label="Send to Neuromancer"
                title="Send (Enter)"
              >
                <Send size={13} />
                <span>Ask</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </aside>
  );
};
