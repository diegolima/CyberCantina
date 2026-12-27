import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { gmApi } from "../api/gm";
import type {
  GmChapterProposal, GmCharacterProposal, GmChatMessage, GmMentionCandidate, GmMentionCategory,
  GmMentionRef, GmModelOverride, GmMovementProposal, GmSourceRef, GmSpatialAccessProposal,
} from "../types";
import type { GmModelMeta, UseGmTalkOptions, UseGmTalkReturn } from "./gmTalkTypes";
import { useGmChapterModelSwitch } from "./useGmChapterModelSwitch";
import { useGmChapterProposals } from "./useGmChapterProposals";
import { useGmCharacterProposals } from "./useGmCharacterProposals";
import { useGmCodexProposals } from "./useGmCodexProposals";
import { useGmMovementProposals } from "./useGmMovementProposals";
import { useGmSpatialAccessProposals } from "./useGmSpatialAccessProposals";
import { formatGmStreamError } from "../utils/gmErrorHelpers";
import {
  applyCategoryDrilldown,
  detectGmMentionTrigger,
  GM_MENTION_CATEGORIES,
  insertGmMentionToken,
  MAX_GM_PINNED_MENTIONS,
  removePinnedMentionFromDraft,
  shouldPopCategoryToBrowse,
  syncPinnedMentionsWithText,
} from "../utils/gmMentions";

const MINIMIZE_ANIMATION_MS = 190;

export type {
  GmModelMeta,
  PendingChapterSwitchMessage,
  UseGmTalkOptions,
  UseGmTalkReturn,
} from "./gmTalkTypes";

export function useGmTalk({
  campaignId,
  activeLeafTurnId,
  unlockLore,
  isCampaignStreaming,
  textareaRef,
  dirtyChapterId,
  onCampaignBundleChange,
  onChapterUpdated,
}: UseGmTalkOptions): UseGmTalkReturn {
  const [isOpen, setIsOpen] = useState(false);
  const [isClosing, setIsClosing] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);

  const [messages, setMessages] = useState<GmChatMessage[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [streamingSources, setStreamingSources] = useState<GmSourceRef[]>([]);
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [toolNotice, setToolNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clearConfirm, setClearConfirm] = useState(false);
  const [isClearing, setIsClearing] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [modelMeta, setModelMeta] = useState<GmModelMeta | null>(null);
  const [draftingMessageId, setDraftingMessageId] = useState<string | null>(null);
  const [savingProposalId, setSavingProposalId] = useState<string | null>(null);
  const [proposalErrors, setProposalErrors] = useState<Record<string, string>>({});

  const [draftText, setDraftText] = useState("");
  const [draftCursorPos, setDraftCursorPos] = useState(0);
  const [pinnedMentions, setPinnedMentions] = useState<GmMentionRef[]>([]);
  const [mentionDismissed, setMentionDismissed] = useState(false);
  const [mentionItems, setMentionItems] = useState<GmMentionCandidate[]>([]);
  const [mentionLoading, setMentionLoading] = useState(false);
  const [mentionSelectedIndex, setMentionSelectedIndex] = useState(0);

  const closeTimerRef = useRef<number | null>(null);
  const clearTimerRef = useRef<number | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const streamingTextRef = useRef("");
  const isStreamingRef = useRef(false);
  const lastLoadedKeyRef = useRef<string | null>(null);
  const prevCampaignIdRef = useRef(campaignId);
  const isMountedRef = useRef(true);

  const chapterModelSwitch = useGmChapterModelSwitch(campaignId, modelMeta);
  const {
    modelOverride,
    pendingSwitchPrompt,
    setPendingSwitchPrompt,
    chapterModelHint,
    setChapterModelHint,
    toolsUnsupportedNotice,
    setToolsUnsupportedNotice,
    readOnlyChapterNotice,
    dismissReadOnlyChapterNotice,
    shouldPromptBeforeSend,
    shouldShowPrePinPrompt,
    maybeShowReadOnlyNotice,
    acceptSwitchAndConsumePending,
    declineSwitchAndConsumePending,
    declineSwitchPrePin,
    switchToChapterModel,
    switchBackToDefaultModel,
    resetForClearChat,
  } = chapterModelSwitch;

  const modelOverrideRef = useRef(modelOverride);
  modelOverrideRef.current = modelOverride;
  const draftTextRef = useRef(draftText);
  draftTextRef.current = draftText;
  const pinnedMentionsRef = useRef(pinnedMentions);
  pinnedMentionsRef.current = pinnedMentions;
  const maybeShowReadOnlyNoticeRef = useRef(maybeShowReadOnlyNotice);
  maybeShowReadOnlyNoticeRef.current = maybeShowReadOnlyNotice;

  const isModeActive = isOpen && !isClosing;

  const focusTextareaAt = useCallback(
    (pos?: number) => {
      window.setTimeout(() => {
        const el = textareaRef.current;
        if (!el) return;
        el.focus();
        const target = pos ?? el.value.length;
        el.setSelectionRange(target, target);
      }, 0);
    },
    [textareaRef]
  );

  // Cleanup all timers & active SSE stream on unmount
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
      if (clearTimerRef.current !== null) window.clearTimeout(clearTimerRef.current);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      streamAbortRef.current?.abort();
      streamAbortRef.current = null;
    };
  }, []);

  // Reset full GM state when switching campaigns
  useEffect(() => {
    if (prevCampaignIdRef.current === campaignId) return;
    prevCampaignIdRef.current = campaignId;
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
    closeTimerRef.current = null;
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    isStreamingRef.current = false;
    streamingTextRef.current = "";
    lastLoadedKeyRef.current = null;

    setIsOpen(false);
    setIsClosing(false);
    setIsExpanded(false);
    setMessages([]);
    setIsLoading(false);
    setIsStreaming(false);
    setStreamingText("");
    setStreamingSources([]);
    setToolStatus(null);
    setToolNotice(null);
    setError(null);
    setClearConfirm(false);
    setIsClearing(false);
    setExpandedSources({});
    setModelMeta(null);
    setDraftingMessageId(null);
    setSavingProposalId(null);
    setProposalErrors({});
    setDraftText("");
    setDraftCursorPos(0);
    setPinnedMentions([]);
    setMentionDismissed(false);
    setMentionItems([]);
    setMentionSelectedIndex(0);
  }, [campaignId]);

  // Load branch-filtered GM messages when drawer opens or active branch/unlock_lore changes while open
  const loadKey = `${campaignId}:${activeLeafTurnId ?? "root"}:${unlockLore ? "1" : "0"}`;
  useEffect(() => {
    if (!isOpen) return;
    if (lastLoadedKeyRef.current === loadKey) return;
    let cancelled = false;
    setIsLoading(true);
    setError(null);

    gmApi
      .getGmMessages(campaignId)
      .then((res) => {
        if (cancelled || !isMountedRef.current) return;
        lastLoadedKeyRef.current = loadKey;
        setMessages(res.messages);
        setModelMeta({
          role: res.gm_model_role,
          modelName: res.gm_model_name,
          temperature: res.gm_temperature,
          maxTokens: res.gm_max_tokens,
          toolsEnabled: Boolean(res.gm_tools_enabled),
          modelOverride: modelOverrideRef.current,
          chapterModelAvailable: Boolean(res.chapter_model_available),
          chapterModelName: res.chapter_model_name ?? "",
          chapterModelContextSize: res.chapter_model_context_size ?? null,
          chapterModelWarning: res.chapter_model_warning ?? null,
        });
        if (!res.gm_tools_enabled) {
          maybeShowReadOnlyNoticeRef.current(
            draftTextRef.current,
            pinnedMentionsRef.current,
            false
          );
        }
      })
      .catch((err) => {
        if (cancelled || !isMountedRef.current) return;
        setError(
          err instanceof Error
            ? err.message
            : "Failed to load Neuromancer GM conversation."
        );
      })
      .finally(() => {
        if (!cancelled && isMountedRef.current) {
          setIsLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [campaignId, isOpen, loadKey]);

  // Detect active @ mention trigger in GM draft
  const mentionTrigger = useMemo(
    () =>
      isModeActive
        ? detectGmMentionTrigger(draftText, draftCursorPos, pinnedMentions)
        : null,
    [isModeActive, draftText, draftCursorPos, pinnedMentions]
  );

  const mentionPopoverOpen = Boolean(mentionTrigger && !mentionDismissed);

  // Reset highlight index when trigger mode/category/query changes
  useEffect(() => {
    setMentionSelectedIndex(0);
  }, [mentionTrigger?.mode, mentionTrigger?.category, mentionTrigger?.query]);

  // Debounced live search for @category: and @<query> triggers
  useEffect(() => {
    if (
      !mentionPopoverOpen ||
      !mentionTrigger ||
      mentionTrigger.mode === "browse"
    ) {
      setMentionLoading(false);
      if (!mentionPopoverOpen) {
        setMentionItems([]);
      }
      return;
    }

    const controller = new AbortController();
    setMentionLoading(true);
    const timer = window.setTimeout(() => {
      gmApi
        .searchGmMentions(
          campaignId,
          {
            category:
              mentionTrigger.mode === "category"
                ? mentionTrigger.category
                : undefined,
            q: mentionTrigger.query || undefined,
            limit:
              mentionTrigger.mode === "category" &&
              mentionTrigger.category === "mechanics"
                ? 30
                : 16,
          },
          controller.signal
        )
        .then((res) => {
          if (!controller.signal.aborted && isMountedRef.current) {
            setMentionItems(res.items);
          }
        })
        .catch(() => {
          if (!controller.signal.aborted && isMountedRef.current) {
            setMentionItems([]);
          }
        })
        .finally(() => {
          if (!controller.signal.aborted && isMountedRef.current) {
            setMentionLoading(false);
          }
        });
    }, 110);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [campaignId, mentionPopoverOpen, mentionTrigger]);

  const stopStreaming = useCallback(() => {
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    isStreamingRef.current = false;
    setIsStreaming(false);
    setStreamingText("");
    setStreamingSources([]);
    setToolStatus(null);
  }, []);

  const sendMessage = useCallback(
    async (
      overrideText?: string,
      overrideMentions?: GmMentionRef[],
      explicitOverride?: GmModelOverride
    ) => {
      const text = (overrideText ?? draftText).trim();
      if (!text || isStreamingRef.current || isCampaignStreaming) return;

      const effectiveMentions = overrideMentions
        ? overrideMentions.slice(0, MAX_GM_PINNED_MENTIONS)
        : syncPinnedMentionsWithText(text, pinnedMentions);

      if (
        explicitOverride === undefined &&
        shouldPromptBeforeSend(text, effectiveMentions)
      ) {
        setPendingSwitchPrompt({
          text,
          mentions: effectiveMentions,
          clearDraftOnSend: overrideText === undefined,
        });
        return;
      }

      maybeShowReadOnlyNotice(text, effectiveMentions);
      const activeOverride = explicitOverride ?? modelOverride;

      if (overrideText === undefined) {
        setDraftText("");
        setDraftCursorPos(0);
        setPinnedMentions([]);
      }
      setMentionDismissed(false);
      setError(null);
      setToolNotice(null);
      setToolsUnsupportedNotice(null);
      setChapterModelHint(null);
      setToolStatus(null);
      setClearConfirm(false);

      const optimisticUserId = `gm-temp-user-${Date.now()}`;
      const optimisticUserMsg: GmChatMessage = {
        id: optimisticUserId,
        campaign_id: campaignId,
        anchor_turn_id: activeLeafTurnId,
        role: "user",
        content: text,
        mentions: effectiveMentions,
        sources: [],
        created_at: new Date().toISOString(),
      };

      setMessages((prev) => [...prev, optimisticUserMsg]);
      isStreamingRef.current = true;
      setIsStreaming(true);
      streamingTextRef.current = "";
      setStreamingText("");
      setStreamingSources([]);

      const controller = new AbortController();
      const reqCampaignId = campaignId;
      streamAbortRef.current = controller;
      const isActiveStream = () =>
        !controller.signal.aborted &&
        prevCampaignIdRef.current === reqCampaignId &&
        isMountedRef.current;
      const streamedMovementProposals: GmMovementProposal[] = [];
      const streamedChapterProposals: GmChapterProposal[] = [];
      const streamedSpatialAccessProposals: GmSpatialAccessProposal[] = [];
      const streamedCharacterProposals: GmCharacterProposal[] = [];

      try {
        let receivedDone = false;
        await gmApi.streamGmChat(
          reqCampaignId,
          {
            message: text,
            mentions: effectiveMentions,
            model_override: activeOverride,
          },
          {
            onMeta: (meta) => {
              if (!isActiveStream()) return;
              const effOverride = meta.model_override ?? activeOverride;
              setModelMeta((prev) => ({
                role: meta.model_role,
                modelName:
                  effOverride === "chapter"
                    ? prev?.modelName || meta.model
                    : meta.model,
                temperature: meta.temperature,
                maxTokens: meta.max_tokens,
                toolsEnabled: Boolean(meta.tools_enabled),
                modelOverride: effOverride,
                chapterModelAvailable: prev?.chapterModelAvailable,
                chapterModelName: prev?.chapterModelName,
                chapterModelContextSize: prev?.chapterModelContextSize,
                chapterModelWarning: prev?.chapterModelWarning,
              }));
              const mergedSources: GmSourceRef[] = [
                ...(meta.pinned_mentions || []),
                ...(meta.retrieved_sources || []),
              ];
              setStreamingSources(mergedSources);
            },
            onToolStatus: (status) => {
              if (!isActiveStream()) return;
              setToolStatus(status.phase === "running" ? status.label : null);
            },
            onNotice: (detail, code) => {
              if (!isActiveStream()) return;
              if (code === "chapter_model_tools_unsupported") {
                setToolsUnsupportedNotice(detail);
              } else {
                setToolNotice(detail);
              }
            },
            onToken: (delta) => {
              if (!isActiveStream()) return;
              setToolStatus(null);
              streamingTextRef.current += delta;
              setStreamingText(streamingTextRef.current);
            },
            onMovementProposal: (ev) => {
              if (!isActiveStream()) return;
              if (ev?.proposal) {
                streamedMovementProposals.push(ev.proposal);
              }
            },
            onChapterProposal: (ev) => {
              if (!isActiveStream()) return;
              if (ev?.proposal) {
                streamedChapterProposals.push(ev.proposal);
              }
            },
            onSpatialAccessProposal: (ev) => {
              if (!isActiveStream()) return;
              if (ev?.proposal) streamedSpatialAccessProposals.push(ev.proposal);
            },
            onCharacterProposal: (ev) => {
              if (isActiveStream() && ev?.proposal) streamedCharacterProposals.push(ev.proposal);
            },
            onChapterModelHint: (ev) => {
              if (!isActiveStream()) return;
              if (ev?.model_name) {
                setChapterModelHint(ev);
              }
            },
            onDone: (done) => {
              if (!isActiveStream()) return;
              receivedDone = true;
              setMessages((prev) => {
                const withoutTemp = prev.filter((m) => m.id !== optimisticUserId);
                return [...withoutTemp, done.user_message, done.assistant_message];
              });
              setStreamingText("");
              setStreamingSources([]);
              setToolStatus(null);
            },
            onError: (detail) => {
              if (!isActiveStream()) return;
              setError(detail);
            },
          },
          controller.signal
        );

        if (!receivedDone && isActiveStream()) {
          const partial = streamingTextRef.current.trim();
          if (
            partial || streamedMovementProposals.length > 0 || streamedChapterProposals.length > 0 ||
            streamedSpatialAccessProposals.length > 0 || streamedCharacterProposals.length > 0
          ) {
            setMessages((prev) => [
              ...prev,
              {
                id: `gm-partial-${Date.now()}`, campaign_id: reqCampaignId, anchor_turn_id: activeLeafTurnId,
                role: "assistant", content: partial, mentions: [], sources: [],
                proposals: [], movement_proposals: streamedMovementProposals,
                chapter_proposals: streamedChapterProposals,
                spatial_access_proposals: streamedSpatialAccessProposals,
                character_proposals: streamedCharacterProposals,
                created_at: new Date().toISOString(),
              },
            ]);
          }
        }
      } catch (err) {
        if (!isMountedRef.current || prevCampaignIdRef.current !== reqCampaignId) {
          return;
        }
        if (controller.signal.aborted) {
          setMessages((prev) => prev.filter((m) => m.id !== optimisticUserId));
        } else {
          setError(formatGmStreamError(err, "Neuromancer"));
        }
      } finally {
        if (streamAbortRef.current === controller) {
          streamAbortRef.current = null;
          isStreamingRef.current = false;
        }
        if (isMountedRef.current && prevCampaignIdRef.current === reqCampaignId) {
          setIsStreaming(false);
          setStreamingText("");
          setStreamingSources([]);
          setToolStatus(null);
        }
      }
    },
    [
      activeLeafTurnId,
      campaignId,
      draftText,
      isCampaignStreaming,
      maybeShowReadOnlyNotice,
      modelOverride,
      pinnedMentions,
      setChapterModelHint,
      setPendingSwitchPrompt,
      setToolsUnsupportedNotice,
      shouldPromptBeforeSend,
    ]
  );

  const open = useCallback(
    (initialMessage?: string | null) => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      setIsClosing(false);
      setIsOpen(true);
      setMentionDismissed(false);

      const trimmed = initialMessage?.trim() ?? "";
      if (trimmed) {
        void sendMessage(trimmed, []);
      }
      focusTextareaAt();
    },
    [focusTextareaAt, sendMessage]
  );

  const openWithChapter = useCallback(
    (chapter: { id: string; chapter_number: number; title?: string }) => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
      setIsClosing(false);
      setIsOpen(true);
      setMentionDismissed(false);

      const label = `Chapter ${chapter.chapter_number}`;
      const ref: GmMentionRef = { kind: "chapter", id: chapter.id, label };
      const nextMentions = pinnedMentions.some(
        (m) => m.kind === "chapter" && m.id === chapter.id
      )
        ? pinnedMentions
        : [...pinnedMentions, ref].slice(0, MAX_GM_PINNED_MENTIONS);

      let nextDraft = draftText;
      if (!new RegExp(`@${label}\\b`, "i").test(nextDraft)) {
        const sep = nextDraft.length > 0 && !/\s$/.test(nextDraft) ? " " : "";
        nextDraft = `${nextDraft}${sep}@${label} `;
      }
      setDraftText(nextDraft);
      setDraftCursorPos(nextDraft.length);
      setPinnedMentions(syncPinnedMentionsWithText(nextDraft, nextMentions));
      maybeShowReadOnlyNotice(nextDraft, nextMentions);
      focusTextareaAt(nextDraft.length);
    },
    [draftText, focusTextareaAt, maybeShowReadOnlyNotice, pinnedMentions]
  );

  const confirmUseChapterModel = useCallback(async () => {
    const pending = acceptSwitchAndConsumePending();
    if (!pending) return;
    if (pending.clearDraftOnSend) {
      setDraftText("");
      setDraftCursorPos(0);
      setPinnedMentions([]);
    }
    await sendMessage(pending.text, pending.mentions, "chapter");
  }, [acceptSwitchAndConsumePending, sendMessage]);

  const keepDefaultModel = useCallback(async () => {
    const pending = declineSwitchAndConsumePending();
    if (!pending) {
      declineSwitchPrePin();
      return;
    }
    if (pending.clearDraftOnSend) {
      setDraftText("");
      setDraftCursorPos(0);
      setPinnedMentions([]);
    }
    await sendMessage(pending.text, pending.mentions, "default");
  }, [declineSwitchAndConsumePending, declineSwitchPrePin, sendMessage]);

  const minimize = useCallback(() => {
    if (!isOpen || isClosing) return;
    setMentionDismissed(true);
    setClearConfirm(false);
    setIsClosing(true);

    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
    }
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      if (!isMountedRef.current) return;
      setIsOpen(false);
      setIsClosing(false);
    }, MINIMIZE_ANIMATION_MS);
  }, [isClosing, isOpen]);

  const toggle = useCallback(() => {
    if (isOpen && !isClosing) {
      minimize();
    } else {
      open();
    }
  }, [isClosing, isOpen, minimize, open]);

  const toggleExpanded = useCallback(() => {
    setIsExpanded((prev) => !prev);
  }, []);

  const handleDraftChange = useCallback((nextText: string, cursorPos: number) => {
    setDraftText(nextText);
    setDraftCursorPos(cursorPos);
    setMentionDismissed(false);
    setPinnedMentions((prev) => syncPinnedMentionsWithText(nextText, prev));
  }, []);

  const handleDraftCursorChange = useCallback((cursorPos: number) => {
    setDraftCursorPos(cursorPos);
  }, []);

  const handleSelectCategory = useCallback(
    (category: GmMentionCategory) => {
      if (!mentionTrigger) return;
      const { nextText, nextCursorPos } = applyCategoryDrilldown(
        draftText,
        mentionTrigger,
        category
      );
      setDraftText(nextText);
      setDraftCursorPos(nextCursorPos);
      setMentionDismissed(false);
      setMentionSelectedIndex(0);
      focusTextareaAt(nextCursorPos);
    },
    [draftText, focusTextareaAt, mentionTrigger]
  );

  const handleSelectCandidate = useCallback(
    (candidate: GmMentionCandidate) => {
      if (!mentionTrigger) return;
      const { nextText, nextCursorPos, mentionRef } = insertGmMentionToken(
        draftText,
        mentionTrigger,
        candidate
      );
      setDraftText(nextText);
      setDraftCursorPos(nextCursorPos);
      const nextPinned = syncPinnedMentionsWithText(nextText, [
        ...pinnedMentionsRef.current,
        mentionRef,
      ]);
      setPinnedMentions(nextPinned);
      maybeShowReadOnlyNoticeRef.current(nextText, nextPinned);
      setMentionDismissed(false);
      setMentionSelectedIndex(0);
      focusTextareaAt(nextCursorPos);
    },
    [draftText, focusTextareaAt, mentionTrigger]
  );

  const handlePopCategoryToBrowse = useCallback((): boolean => {
    const popped = shouldPopCategoryToBrowse(draftText, draftCursorPos);
    if (!popped) return false;
    setDraftText(popped.nextText);
    setDraftCursorPos(popped.nextCursorPos);
    setMentionDismissed(false);
    setMentionSelectedIndex(0);
    focusTextareaAt(popped.nextCursorPos);
    return true;
  }, [draftCursorPos, draftText, focusTextareaAt]);

  const dismissMentionPopover = useCallback(() => {
    setMentionDismissed(true);
  }, []);

  const handleRemovePinnedMention = useCallback(
    (ref: GmMentionRef) => {
      const { nextText, nextMentions } = removePinnedMentionFromDraft(
        draftText,
        pinnedMentions,
        ref
      );
      setDraftText(nextText);
      setDraftCursorPos(nextText.length);
      setPinnedMentions(nextMentions);
    },
    [draftText, pinnedMentions]
  );

  const insertAtTrigger = useCallback(() => {
    const needsSpace = draftText.length > 0 && !/\s$/.test(draftText);
    const nextText = `${draftText}${needsSpace ? " @" : "@"}`;
    const nextPos = nextText.length;
    setDraftText(nextText);
    setDraftCursorPos(nextPos);
    setMentionDismissed(false);
    setMentionSelectedIndex(0);
    focusTextareaAt(nextPos);
  }, [draftText, focusTextareaAt]);

  const handleClearChat = useCallback(async () => {
    if (isStreamingRef.current || isClearing) return;
    if (!clearConfirm) {
      setClearConfirm(true);
      if (clearTimerRef.current !== null) window.clearTimeout(clearTimerRef.current);
      clearTimerRef.current = window.setTimeout(() => {
        clearTimerRef.current = null;
        if (isMountedRef.current) setClearConfirm(false);
      }, 4000);
      return;
    }

    if (clearTimerRef.current !== null) {
      window.clearTimeout(clearTimerRef.current);
      clearTimerRef.current = null;
    }
    setIsClearing(true);
    setError(null);
    try {
      await gmApi.clearGmMessages(campaignId);
      if (!isMountedRef.current) return;
      setMessages([]);
      setExpandedSources({});
      setProposalErrors({});
      setDraftingMessageId(null);
      setSavingProposalId(null);
      setClearConfirm(false);
      resetForClearChat();
    } catch (err) {
      if (!isMountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Failed to clear GM chat."
      );
    } finally {
      if (isMountedRef.current) {
        setIsClearing(false);
      }
    }
  }, [campaignId, clearConfirm, isClearing, resetForClearChat]);

  const copyMessage = useCallback((id: string, content: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(content).catch(() => {});
    }
    setCopiedId(id);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      if (isMountedRef.current) {
        setCopiedId((curr) => (curr === id ? null : curr));
      }
    }, 1500);
  }, []);

  const toggleSources = useCallback((id: string) => {
    setExpandedSources((prev) => ({ ...prev, [id]: !prev[id] }));
  }, []);

  const { draftCodexEntry, confirmCodexProposal, cancelCodexProposal } =
    useGmCodexProposals({
      campaignId,
      prevCampaignIdRef,
      isCampaignStreaming,
      isStreamingRef,
      isMountedRef,
      draftingMessageId,
      savingProposalId,
      setDraftingMessageId,
      setSavingProposalId,
      setProposalErrors,
      setError,
      setMessages,
      onCampaignBundleChange,
    });

  const { confirmMovementProposal, cancelMovementProposal } =
    useGmMovementProposals({
      campaignId,
      prevCampaignIdRef,
      isMountedRef,
      savingProposalId,
      setSavingProposalId,
      setProposalErrors,
      setMessages,
      onCampaignBundleChange,
    });

  const { confirmChapterProposal, cancelChapterProposal } = useGmChapterProposals({
    campaignId, prevCampaignIdRef, isMountedRef, savingProposalId, setSavingProposalId,
    setProposalErrors, setMessages, dirtyChapterId, onCampaignBundleChange, onChapterUpdated,
  });

  const { confirmSpatialAccessProposal, cancelSpatialAccessProposal } = useGmSpatialAccessProposals({
    campaignId, prevCampaignIdRef, isMountedRef, savingProposalId, setSavingProposalId,
    setProposalErrors, setMessages, onCampaignBundleChange,
  });
  const { confirmCharacterProposal, cancelCharacterProposal } = useGmCharacterProposals({
    campaignId, prevCampaignIdRef, isMountedRef, savingProposalId, setSavingProposalId,
    setProposalErrors, setMessages, onCampaignBundleChange,
  });

  const showChapterSwitchPrompt =
    Boolean(pendingSwitchPrompt) ||
    shouldShowPrePinPrompt(draftText, pinnedMentions);

  // Keep mentionSelectedIndex clamped when candidate list shrinks
  useEffect(() => {
    const maxLen =
      mentionTrigger?.mode === "browse"
        ? GM_MENTION_CATEGORIES.length
        : mentionItems.length;
    if (maxLen > 0 && mentionSelectedIndex >= maxLen) {
      setMentionSelectedIndex(0);
    }
  }, [mentionItems.length, mentionSelectedIndex, mentionTrigger?.mode]);

  return {
    isOpen, isClosing, isExpanded, isModeActive, messages, isLoading, isStreaming,
    streamingText, streamingSources, toolStatus, toolNotice, error, clearConfirm, isClearing,
    copiedId, expandedSources, modelMeta, draftingMessageId, savingProposalId, proposalErrors,
    draftText, pinnedMentions, mentionTrigger, mentionPopoverOpen, mentionItems, mentionLoading, mentionSelectedIndex,
    open, openWithChapter, minimize, toggle, toggleExpanded,
    dismissError: () => setError(null),
    dismissToolNotice: () => setToolNotice(null),
    modelOverride, showChapterSwitchPrompt,
    pendingChapterSwitch: pendingSwitchPrompt,
    chapterModelHint, toolsUnsupportedNotice, readOnlyChapterNotice,
    confirmUseChapterModel, keepDefaultModel, switchToChapterModel, switchBackToDefaultModel,
    dismissChapterModelHint: () => setChapterModelHint(null),
    dismissToolsUnsupportedNotice: () => setToolsUnsupportedNotice(null),
    dismissReadOnlyChapterNotice, setMentionSelectedIndex,
    handleDraftChange, handleDraftCursorChange, handleSelectCategory, handleSelectCandidate,
    handlePopCategoryToBrowse, dismissMentionPopover, handleRemovePinnedMention, insertAtTrigger,
    sendMessage, stopStreaming, handleClearChat, copyMessage, toggleSources, draftCodexEntry,
    confirmCodexProposal, cancelCodexProposal, confirmMovementProposal, cancelMovementProposal,
    confirmChapterProposal, cancelChapterProposal, confirmSpatialAccessProposal, cancelSpatialAccessProposal,
    confirmCharacterProposal, cancelCharacterProposal,
  };
}
