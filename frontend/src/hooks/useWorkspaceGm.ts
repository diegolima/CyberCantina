import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { workspaceGmApi } from "../api/workspaceGm";
import { getProviderCredential } from "../local/credentialVault";
import { useOptionalLocalRelay } from "../providers/LocalRelayContext";
import type {
  WorkspaceGmActiveContext,
  WorkspaceGmActiveContextKind,
  WorkspaceGmMentionCandidate,
  WorkspaceGmMentionCategory,
  WorkspaceGmMentionRef,
  WorkspaceGmMessage,
  WorkspaceGmProposal,
  WorkspaceGmSourceRef,
  WorkspaceGmStatusResponse,
} from "../types";
import { formatGmStreamError, type GmFailedPrompt } from "../utils/gmErrorHelpers";
import {
  applyWorkspaceCategoryDrilldown,
  computeWorkspaceGmAvailability,
  detectWorkspaceGmMentionTrigger,
  insertWorkspaceGmMentionToken,
  removeWorkspacePinnedMentionFromDraft,
  shouldPopWorkspaceCategoryToBrowse,
  shouldToggleWorkspaceGmShortcut,
  syncWorkspacePinnedMentionsWithText,
  WORKSPACE_GM_MENTION_CATEGORIES,
} from "../utils/workspaceGmHelpers";
import { useOverlayBackHandler } from "./useOverlayBackHandler";
import type { UseWorkspaceGmOptions, UseWorkspaceGmReturn } from "./workspaceGmTypes";

export type { UseWorkspaceGmOptions, UseWorkspaceGmReturn } from "./workspaceGmTypes";

const WORKSPACE_GM_CLOSE_ANIMATION_MS = 190;

export function useWorkspaceGm({
  currentUser,
  profileModels,
  appSettings,
  allowUserProviders,
}: UseWorkspaceGmOptions): UseWorkspaceGmReturn {
  const relay = useOptionalLocalRelay();
  const relayWsState = relay?.wsState ?? "idle";
  const relayAllProviders = useMemo(
    () => relay?.allProviders ?? [],
    [relay?.allProviders]
  );
  const relayWebgpuSupported = relay?.webgpuSupported ?? null;
  const relayWebgpuError = relay?.webgpuError ?? null;

  const [isOpen, setIsOpen] = useState(false);
  const [isClosing, setIsClosing] = useState(false);
  const [activeContext, setActiveContext] = useState<WorkspaceGmActiveContext | null>(null);
  const [messages, setMessages] = useState<WorkspaceGmMessage[]>([]);
  const [status, setStatus] = useState<WorkspaceGmStatusResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [streamingSources, setStreamingSources] = useState<WorkspaceGmSourceRef[]>([]);
  const [streamingProposals, setStreamingProposals] = useState<WorkspaceGmProposal[]>([]);
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [toolNotice, setToolNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failedPrompt, setFailedPrompt] = useState<GmFailedPrompt<WorkspaceGmMentionRef> | null>(null);
  const [clearConfirm, setClearConfirm] = useState(false);
  const [isClearing, setIsClearing] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [draftText, setDraftText] = useState("");
  const [draftCursorPos, setDraftCursorPos] = useState(0);
  const [pinnedMentions, setPinnedMentions] = useState<WorkspaceGmMentionRef[]>([]);
  const [mentionDismissed, setMentionDismissed] = useState(false);
  const [mentionItems, setMentionItems] = useState<WorkspaceGmMentionCandidate[]>([]);
  const [mentionLoading, setMentionLoading] = useState(false);
  const [mentionSelectedIndex, setMentionSelectedIndex] = useState(0);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const clearTimerRef = useRef<number | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const isMountedRef = useRef(true);
  const streamingTextRef = useRef("");
  const hasLoadedHistoryRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      streamAbortRef.current?.abort();
      if (clearTimerRef.current !== null) window.clearTimeout(clearTimerRef.current);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
    };
  }, []);

  const userId = currentUser?.id ?? null;
  const userIdRef = useRef<string | null>(userId);
  userIdRef.current = userId;
  const manualStopCtrlRef = useRef<AbortController | null>(null);
  const userRole = currentUser?.role ?? null;
  const canConfigureProviders =
    userRole === "admin" || allowUserProviders;

  const availability = useMemo(
    () =>
      computeWorkspaceGmAvailability(status, {
        wsState: relayWsState,
        allProviders: relayAllProviders,
        webgpuSupported: relayWebgpuSupported,
        webgpuError: relayWebgpuError,
        hasBrowserCredential: Boolean(
          userId && status?.provider_id && getProviderCredential(userId, status.provider_id)
        ),
        canConfigureProviders,
      }),
    [
      status,
      userId,
      relayWsState,
      relayAllProviders,
      relayWebgpuSupported,
      relayWebgpuError,
      canConfigureProviders,
    ]
  );

  const refreshStatus = useCallback(
    async (probe = false) => {
      const reqUserId = userId;
      if (!reqUserId) {
        setStatus(null);
        return;
      }
      try {
        const res = await workspaceGmApi.getWorkspaceGmStatus(probe);
        if (isMountedRef.current && userIdRef.current === reqUserId) {
          setStatus(res);
        }
      } catch {
        // Leave existing status on transient network failure
      }
    },
    [userId]
  );

  const loadMessages = useCallback(async () => {
    const reqUserId = userId;
    if (!reqUserId) return;
    setIsLoading(true);
    try {
      const res = await workspaceGmApi.getWorkspaceGmMessages();
      if (!isMountedRef.current || userIdRef.current !== reqUserId) return;
      setMessages(res.messages);
      setStatus(res.status);
      hasLoadedHistoryRef.current = true;
    } catch (err) {
      if (isMountedRef.current && userIdRef.current === reqUserId) {
        setError(
          err instanceof Error ? err.message : "Failed to load Workspace chat."
        );
      }
    } finally {
      if (isMountedRef.current && userIdRef.current === reqUserId) {
        setIsLoading(false);
      }
    }
  }, [userId]);

  const resetLocalHistory = useCallback(() => {
    manualStopCtrlRef.current = null;
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    hasLoadedHistoryRef.current = false;
    setIsLoading(false);
    setMessages([]);
    setActiveContext(null);
    setDraftText("");
    setDraftCursorPos(0);
    setPinnedMentions([]);
    setStreamingText("");
    streamingTextRef.current = "";
    setStreamingSources([]);
    setStreamingProposals([]);
    setToolStatus(null);
    setToolNotice(null);
    setError(null);
    setFailedPrompt(null);
    setClearConfirm(false);
    setExpandedSources({});
    setIsStreaming(false);
  }, []);

  // Reset state on user switch/logout
  useEffect(() => {
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
    closeTimerRef.current = null;
    resetLocalHistory();
    setIsOpen(false);
    setIsClosing(false);
    if (userId) void refreshStatus(false);
    else setStatus(null);
  }, [userId, refreshStatus, resetLocalHistory]);

  // Refresh availability when effective model settings or relay state change
  useEffect(() => {
    if (!userId) return;
    void refreshStatus(false);
  }, [userId, profileModels, appSettings, relayWsState, relayAllProviders, relayWebgpuSupported, refreshStatus]);

  const openDrawer = useCallback(
    (context?: WorkspaceGmActiveContext | null) => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      if (context !== undefined) {
        setActiveContext(context);
      }
      setIsClosing(false);
      setIsOpen(true);
      if (!hasLoadedHistoryRef.current) {
        void loadMessages();
      } else {
        void refreshStatus(true);
      }
    },
    [loadMessages, refreshStatus]
  );

  const closeDrawer = useCallback(() => {
    if (!isOpen || isClosing) return;
    setMentionDismissed(true);
    setClearConfirm(false);

    const prefersReducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (prefersReducedMotion) {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      setIsOpen(false);
      setIsClosing(false);
      return;
    }

    setIsClosing(true);
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
    }
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      if (!isMountedRef.current) return;
      setIsOpen(false);
      setIsClosing(false);
    }, WORKSPACE_GM_CLOSE_ANIMATION_MS);
  }, [isClosing, isOpen]);

  const toggleDrawer = useCallback(
    (context?: WorkspaceGmActiveContext | null) => {
      if (!isOpen || isClosing) {
        openDrawer(context);
        return;
      }
      if (context !== undefined) {
        const nextKind = context?.kind ?? null;
        const nextId = context?.id ?? null;
        const curKind = activeContext?.kind ?? null;
        const curId = activeContext?.id ?? null;
        if (nextKind !== curKind || nextId !== curId) {
          openDrawer(context);
          return;
        }
      }
      closeDrawer();
    },
    [isOpen, isClosing, activeContext, closeDrawer, openDrawer]
  );

  useOverlayBackHandler({
    id: "workspace-gm-drawer",
    isOpen: isOpen && !isClosing,
    onClose: closeDrawer,
    priority: 10,
  });

  const availabilityRef = useRef(availability);
  availabilityRef.current = availability;
  const toggleDrawerRef = useRef(toggleDrawer);
  toggleDrawerRef.current = toggleDrawer;

  useEffect(() => {
    if (!userId || typeof window === "undefined") return;
    const handleKeyDown = (e: KeyboardEvent) => {
      const hasBlockingDialog =
        typeof document !== "undefined" &&
        Boolean(document.querySelector('[data-workspace-gm-shortcut-blocked="true"]'));
      if (!shouldToggleWorkspaceGmShortcut(e, hasBlockingDialog)) return;
      if ((!isOpen || isClosing) && !availabilityRef.current.available) return;
      e.preventDefault();
      toggleDrawerRef.current();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [userId, isOpen, isClosing]);

  const clearActiveContext = useCallback(() => {
    setActiveContext(null);
  }, []);

  const clearActiveContextIfMatch = useCallback(
    (kind: WorkspaceGmActiveContextKind, id?: string) => {
      setActiveContext((prev) => {
        if (!prev || prev.kind !== kind) return prev;
        if (id !== undefined && prev.id !== id) return prev;
        return null;
      });
    },
    []
  );

  const remapActiveContextId = useCallback(
    (kind: WorkspaceGmActiveContextKind, oldId: string, newId: string, newLabel?: string) => {
      setActiveContext((prev) =>
        prev && prev.kind === kind && prev.id === oldId
          ? { ...prev, id: newId, label: newLabel || prev.label }
          : prev
      );
    },
    []
  );

  const replaceMessageProposal = useCallback(
    (messageId: string, updatedProposal: WorkspaceGmProposal) => {
      setMessages((prev) =>
        prev.map((msg) =>
          msg.id !== messageId
            ? msg
            : {
                ...msg,
                proposals: (msg.proposals ?? []).map((prop) =>
                  prop.proposal_id === updatedProposal.proposal_id ? updatedProposal : prop
                ),
              }
        )
      );
    },
    []
  );

  const mentionTrigger = useMemo(
    () =>
      mentionDismissed
        ? null
        : detectWorkspaceGmMentionTrigger(
            draftText,
            draftCursorPos,
            pinnedMentions
          ),
    [draftText, draftCursorPos, pinnedMentions, mentionDismissed]
  );

  const mentionPopoverOpen = Boolean(mentionTrigger);

  const mentionCategory =
    mentionTrigger?.mode === "category" ? mentionTrigger.category : undefined;
  const mentionQuery = mentionTrigger?.query ?? "";
  const mentionMode = mentionTrigger?.mode;
  const activeWorldId =
    activeContext?.kind === "world" ? activeContext.id : activeContext?.world_id ?? undefined;

  useEffect(() => {
    if (!isOpen || !mentionMode || mentionMode === "browse") {
      setMentionItems([]);
      setMentionLoading(false);
      return;
    }
    const ctrl = new AbortController();
    setMentionLoading(true);
    const timer = window.setTimeout(() => {
      void workspaceGmApi
        .searchWorkspaceGmMentions(
          { category: mentionCategory, q: mentionQuery, limit: 25, active_world_id: activeWorldId },
          ctrl.signal
        )
        .then((res) => {
          if (!isMountedRef.current || ctrl.signal.aborted) return;
          setMentionItems(res.items);
          setMentionSelectedIndex(0);
        })
        .catch(() => {
          if (!isMountedRef.current || ctrl.signal.aborted) return;
          setMentionItems([]);
        })
        .finally(() => {
          if (isMountedRef.current && !ctrl.signal.aborted) {
            setMentionLoading(false);
          }
        });
    }, 110);

    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [isOpen, mentionMode, mentionCategory, mentionQuery, activeWorldId]);

  const handleDraftChange = useCallback(
    (nextText: string, cursorPos: number) => {
      setDraftText(nextText);
      setDraftCursorPos(cursorPos);
      setMentionDismissed(false);
      setPinnedMentions((prev) =>
        syncWorkspacePinnedMentionsWithText(nextText, prev)
      );
    },
    []
  );

  const handleDraftCursorChange = useCallback((cursorPos: number) => {
    setDraftCursorPos(cursorPos);
  }, []);

  const focusDraftCursor = useCallback((cursor: number) => {
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(cursor, cursor);
      }
    });
  }, []);

  const handleSelectCategory = useCallback(
    (category: WorkspaceGmMentionCategory) => {
      if (!mentionTrigger) return;
      const { nextText, nextCursor } = applyWorkspaceCategoryDrilldown(
        draftText,
        mentionTrigger,
        category
      );
      setDraftText(nextText);
      setDraftCursorPos(nextCursor);
      setMentionDismissed(false);
      setMentionSelectedIndex(0);
      focusDraftCursor(nextCursor);
    },
    [draftText, focusDraftCursor, mentionTrigger]
  );

  const handleSelectCandidate = useCallback(
    (candidate: WorkspaceGmMentionCandidate) => {
      if (!mentionTrigger) return;
      const { nextText, nextCursor, nextMentions } =
        insertWorkspaceGmMentionToken(
          draftText,
          mentionTrigger,
          candidate,
          pinnedMentions
        );
      setDraftText(nextText);
      setDraftCursorPos(nextCursor);
      setPinnedMentions(nextMentions);
      setMentionDismissed(false);
      setMentionSelectedIndex(0);
      focusDraftCursor(nextCursor);
    },
    [draftText, focusDraftCursor, mentionTrigger, pinnedMentions]
  );

  const handlePopCategoryToBrowse = useCallback(() => {
    if (!shouldPopWorkspaceCategoryToBrowse(mentionTrigger, "Backspace")) {
      return false;
    }
    if (!mentionTrigger) return false;
    const before = draftText.slice(0, mentionTrigger.tokenStart);
    const after = draftText.slice(mentionTrigger.tokenEnd);
    const nextText = `${before}@${after}`;
    const nextCursor = before.length + 1;
    setDraftText(nextText);
    setDraftCursorPos(nextCursor);
    setMentionSelectedIndex(0);
    focusDraftCursor(nextCursor);
    return true;
  }, [draftText, focusDraftCursor, mentionTrigger]);

  const dismissMentionPopover = useCallback(() => {
    setMentionDismissed(true);
  }, []);

  const handleRemovePinnedMention = useCallback(
    (ref: WorkspaceGmMentionRef) => {
      const { nextText, nextMentions } = removeWorkspacePinnedMentionFromDraft(
        draftText,
        pinnedMentions,
        ref
      );
      setDraftText(nextText);
      setPinnedMentions(nextMentions);
    },
    [draftText, pinnedMentions]
  );

  const insertAtTrigger = useCallback(() => {
    const el = textareaRef.current;
    const cursor = el?.selectionStart ?? draftText.length;
    const before = draftText.slice(0, cursor);
    const after = draftText.slice(cursor);
    const needsSpace = before.length > 0 && !/\s$/.test(before);
    const insert = needsSpace ? " @" : "@";
    const nextText = `${before}${insert}${after}`;
    const nextCursor = before.length + insert.length;
    setDraftText(nextText);
    setDraftCursorPos(nextCursor);
    setMentionDismissed(false);
    setMentionSelectedIndex(0);
    focusDraftCursor(nextCursor);
  }, [draftText, focusDraftCursor]);

  const stopStreaming = useCallback(() => {
    const active = streamAbortRef.current;
    manualStopCtrlRef.current = active;
    active?.abort();
    streamAbortRef.current = null;
    if (isMountedRef.current) {
      setIsStreaming(false);
      setToolStatus(null);
    }
  }, []);

  const sendMessage = useCallback(
    async (
      overrideText?: string,
      overrideMentions?: WorkspaceGmMentionRef[]
    ) => {
      const reqUserId = userId;
      const text = (overrideText ?? draftText).trim();
      if (!text || isStreaming || !reqUserId) return;
      const mentions = overrideMentions ?? pinnedMentions;

      setError(null);
      setFailedPrompt(null);
      setToolNotice(null);
      setToolStatus(null);
      setStreamingText("");
      streamingTextRef.current = "";
      setStreamingSources([]);
      setStreamingProposals([]);
      setIsStreaming(true);

      if (overrideText === undefined) {
        setDraftText("");
        setDraftCursorPos(0);
        setPinnedMentions([]);
      }
      setMentionDismissed(true);

      const optimisticUser: WorkspaceGmMessage = {
        id: `temp_user_${Date.now()}`,
        user_id: reqUserId,
        role: "user",
        content: text,
        active_context: activeContext,
        mentions,
        sources: [],
        proposals: [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimisticUser]);

      const ctrl = new AbortController();
      streamAbortRef.current = ctrl;
      let settled = false;
      const isForCurrentUser = () =>
        isMountedRef.current && userIdRef.current === reqUserId;

      try {
        await workspaceGmApi.streamWorkspaceGmChat(
          {
            message: text,
            active_context: activeContext,
            mentions,
          },
          {
            onMeta: (meta) => {
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setStreamingSources(meta.sources ?? []);
            },
            onToolStatus: (ev) => {
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setToolStatus(ev.phase === "running" ? ev.label : null);
            },
            onNotice: (detail) => {
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setToolNotice(detail);
            },
            onProposal: (proposal) => {
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setStreamingProposals((prev) => [...prev, proposal]);
            },
            onToken: (delta) => {
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              streamingTextRef.current += delta;
              setStreamingText(streamingTextRef.current);
            },
            onDone: (done) => {
              settled = true;
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setMessages((prev) => [
                ...prev.filter((m) => m.id !== optimisticUser.id),
                done.user_message,
                done.assistant_message,
              ]);
              setStreamingText("");
              streamingTextRef.current = "";
              setStreamingSources([]);
              setStreamingProposals([]);
              setToolStatus(null);
              setIsStreaming(false);
            },
            onError: (detail) => {
              settled = true;
              if (!isForCurrentUser() || ctrl.signal.aborted) return;
              setError(detail);
              setFailedPrompt({ tempMessageId: optimisticUser.id, text, mentions });
              setStreamingText("");
              streamingTextRef.current = "";
              setStreamingProposals([]);
              setToolStatus(null);
              setIsStreaming(false);
            },
          },
          ctrl.signal
        );
        if (!settled && isForCurrentUser()) {
          if (!ctrl.signal.aborted) {
            setError(
              "Neuromancer stream ended unexpectedly before completing. Large multi-field edits can take longer — try again or split the request into fewer changes at a time."
            );
            setFailedPrompt({ tempMessageId: optimisticUser.id, text, mentions });
          } else {
            setMessages((prev) => prev.filter((m) => m.id !== optimisticUser.id));
          }
          setStreamingText("");
          streamingTextRef.current = "";
          setStreamingProposals([]);
          setToolStatus(null);
          setIsStreaming(false);
        }
      } catch (err) {
        if (!isForCurrentUser()) return;
        const isAbort =
          err instanceof Error && err.name === "AbortError";
        if (isAbort) {
          setMessages((prev) => prev.filter((m) => m.id !== optimisticUser.id));
          if (manualStopCtrlRef.current === ctrl) {
            setDraftText((curr) => (curr.trim() ? curr : text));
            setPinnedMentions((curr) => (curr.length > 0 ? curr : mentions));
          }
        } else {
          setError(formatGmStreamError(err, "Neuromancer"));
          setFailedPrompt({ tempMessageId: optimisticUser.id, text, mentions });
        }
        setStreamingText("");
        streamingTextRef.current = "";
        setStreamingProposals([]);
        setToolStatus(null);
        setIsStreaming(false);
      } finally {
        if (manualStopCtrlRef.current === ctrl) {
          manualStopCtrlRef.current = null;
        }
        if (streamAbortRef.current === ctrl) {
          streamAbortRef.current = null;
        }
      }
    },
    [activeContext, draftText, isStreaming, pinnedMentions, userId]
  );

  const handleClearChat = useCallback(async () => {
    if (isStreaming || isClearing) return;
    if (!clearConfirm) {
      setClearConfirm(true);
      if (clearTimerRef.current !== null) window.clearTimeout(clearTimerRef.current);
      clearTimerRef.current = window.setTimeout(() => {
        if (isMountedRef.current) setClearConfirm(false);
      }, 3000);
      return;
    }
    const reqUserId = userId;
    setIsClearing(true);
    try {
      await workspaceGmApi.clearWorkspaceGmMessages();
      if (!isMountedRef.current || userIdRef.current !== reqUserId) return;
      setMessages([]);
      setFailedPrompt(null);
      setClearConfirm(false);
    } catch (err) {
      if (isMountedRef.current && userIdRef.current === reqUserId) {
        setError(err instanceof Error ? err.message : "Failed to clear chat.");
      }
    } finally {
      if (isMountedRef.current && userIdRef.current === reqUserId) setIsClearing(false);
    }
  }, [clearConfirm, isClearing, isStreaming, userId]);

  const copyMessage = useCallback((id: string, content: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(content).catch(() => {});
    }
    setCopiedId(id);
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => {
      if (isMountedRef.current) setCopiedId(null);
    }, 1500);
  }, []);

  const toggleSources = useCallback((id: string) => {
    setExpandedSources((prev) => ({ ...prev, [id]: !prev[id] }));
  }, []);

  const dismissError = useCallback(() => {
    setError(null);
    setFailedPrompt(null);
  }, []);
  const retryFailedMessage = useCallback(() => {
    if (!failedPrompt || isStreaming) return;
    const target = failedPrompt;
    setFailedPrompt(null);
    setError(null);
    setMessages((prev) => prev.filter((m) => m.id !== target.tempMessageId));
    void sendMessage(target.text, target.mentions);
  }, [failedPrompt, isStreaming, sendMessage]);
  const restoreFailedMessageToDraft = useCallback(() => {
    if (!failedPrompt) return;
    setDraftText(failedPrompt.text);
    setDraftCursorPos(failedPrompt.text.length);
    setPinnedMentions(failedPrompt.mentions);
    setFailedPrompt(null);
    setError(null);
    focusDraftCursor(failedPrompt.text.length);
  }, [failedPrompt, focusDraftCursor]);
  const dismissToolNotice = useCallback(() => setToolNotice(null), []);

  // Keep mention category list referenced for bundle sanity
  void WORKSPACE_GM_MENTION_CATEGORIES;

  return {
    isOpen, isClosing, activeContext, messages, status, availability,
    isLoading, isStreaming, streamingText, streamingSources, streamingProposals,
    toolStatus, toolNotice, error, failedPrompt, clearConfirm, isClearing,
    copiedId, expandedSources, draftText, pinnedMentions, mentionTrigger,
    mentionPopoverOpen, mentionItems, mentionLoading, mentionSelectedIndex,
    textareaRef, openDrawer, closeDrawer, toggleDrawer, setActiveContext,
    clearActiveContext, clearActiveContextIfMatch, remapActiveContextId,
    replaceMessageProposal, refreshStatus, sendMessage, stopStreaming,
    handleClearChat, copyMessage, toggleSources, resetLocalHistory, dismissError,
    retryFailedMessage, restoreFailedMessageToDraft, dismissToolNotice,
    setMentionSelectedIndex, handleDraftChange, handleDraftCursorChange,
    handleSelectCategory, handleSelectCandidate, handlePopCategoryToBrowse,
    dismissMentionPopover, handleRemovePinnedMention, insertAtTrigger,
  };
}
