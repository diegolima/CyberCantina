import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOverlayBackHandler } from "../../../hooks/useOverlayBackHandler";
import type {
  ActiveSlashCommand,
  CampaignStateBundle,
  CharacterChoiceSet,
  ComposerPopoverId,
  ComposerTrayId,
  PendingGmChapterLaunch,
  TurnNodeRecord,
} from "../../../types";
import type { ActiveAgentModalTarget } from "../../inspector/AgentChangesModal";
import { findChapterForTurnIdInTree, getActiveBranchTreeNodes } from "../../../utils/turnTree";
import type { ContextHealthTab } from "../ContextHealthModal";
import { splitWorldClockDisplay } from "../worldClockDisplay";
import type { StashedComposerDraft } from "../stage/chatStageHelpers";

export interface UseChatStageEffectsParams {
  bundle: CampaignStateBundle;
  isMobileLayout: boolean;
  lastTurnId: string | undefined;
  lastBranchTurn: TurnNodeRecord | undefined;
  activeAgentModal: ActiveAgentModalTarget | null;
  setActiveAgentModal: React.Dispatch<
    React.SetStateAction<ActiveAgentModalTarget | null>
  >;
  isContextHealthOpen: boolean;
  setIsContextHealthOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setInspectedTelemetryTurnId: React.Dispatch<
    React.SetStateAction<string | null>
  >;
  setContextHealthInitialTab: React.Dispatch<
    React.SetStateAction<ContextHealthTab>
  >;
  contextHealthRequest: { tab: ContextHealthTab; nonce: number } | null;
  pendingGmChapterLaunch?: PendingGmChapterLaunch | null;
  onConsumeGmChapterLaunch?: () => void;
  gmTalk: {
    isOpen: boolean;
    isClosing: boolean;
    mentionPopoverOpen: boolean;
    minimize: () => void;
    dismissMentionPopover: () => void;
    openWithChapter: (chapter: {
      id: string;
      chapter_number: number;
      title?: string;
    }) => void;
  };
  gmDrawerRef: React.RefObject<HTMLElement | null>;
  composerBarRef: React.RefObject<HTMLFormElement | null>;
  turnFeedRef: React.RefObject<HTMLDivElement | null>;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  scrollTargetTurn: { turnId: string; nonce: number; highlight?: boolean } | null;
  focusComposerNonce: number;
  ensureTurnLoaded?: (turnId: string) => Promise<boolean>;
  setExpandedChapterIds: React.Dispatch<
    React.SetStateAction<Record<string, boolean>>
  >;
  setHighlightedTurnId: React.Dispatch<React.SetStateAction<string | null>>;
  setShowJumpToLatest: React.Dispatch<React.SetStateAction<boolean>>;
  setNextTurnRouteOverride: React.Dispatch<React.SetStateAction<string | null>>;
  setReleaseStickyRoutePending: React.Dispatch<React.SetStateAction<boolean>>;
  setEditingTurn: React.Dispatch<React.SetStateAction<TurnNodeRecord | null>>;
  stashedDraftRef: React.MutableRefObject<StashedComposerDraft | null>;
  handleCancelEditRef: React.MutableRefObject<() => void>;
  setActiveSlash: React.Dispatch<
    React.SetStateAction<ActiveSlashCommand | null>
  >;
  setSlashCursorPos: React.Dispatch<React.SetStateAction<number>>;
  setSubmitSlashError: React.Dispatch<React.SetStateAction<string | null>>;
  setSlashPickerDismissed: React.Dispatch<React.SetStateAction<boolean>>;
  setActivePopover: React.Dispatch<React.SetStateAction<ComposerPopoverId>>;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  setStagedChoices: React.Dispatch<
    React.SetStateAction<Record<string, CharacterChoiceSet>>
  >;
  setOpenTurnPopover: React.Dispatch<
    React.SetStateAction<{ turnId: string; kind: "model" | "swipe" } | null>
  >;
  resetMagicWand: () => void;
  clearProseGuidance: () => void;
}

export function useChatStageEffects({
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
  ensureTurnLoaded,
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
  setStagedChoices,
  setOpenTurnPopover,
  resetMagicWand,
  clearProseGuidance,
}: UseChatStageEffectsParams) {
  const [openCognitionIds, setOpenCognitionIds] = useState<
    Record<string, boolean>
  >({});
  const [openMemoryIds, setOpenMemoryIds] = useState<Record<string, boolean>>(
    {}
  );
  const [arrivalManualOverrides, setArrivalManualOverrides] = useState<
    Record<string, boolean>
  >({});

  const lastIdForToggleRef = useRef<string | undefined>(
    bundle.campaign.active_leaf_turn_id ??
      bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id
  );
  lastIdForToggleRef.current =
    bundle.campaign.active_leaf_turn_id ??
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id;
  const isMobileLayoutRef = useRef(isMobileLayout);
  isMobileLayoutRef.current = isMobileLayout;

  const handleToggleArrivalCard = useCallback(
    (cardKey: string, currentlyExpanded: boolean) => {
      setArrivalManualOverrides((prev) => ({
        ...prev,
        [cardKey]: !currentlyExpanded,
      }));
    },
    []
  );

  const toggleCognition = useCallback((id: string) => {
    const defaultForTurn =
      !isMobileLayoutRef.current && id === lastIdForToggleRef.current;
    setOpenCognitionIds((prev) => ({
      ...prev,
      [id]: !(prev[id] ?? defaultForTurn),
    }));
  }, []);

  const toggleMemories = useCallback((id: string) => {
    setOpenMemoryIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }, []);
  useEffect(() => {
    setNextTurnRouteOverride(null);
    setReleaseStickyRoutePending(false);
  }, [
    bundle.campaign.id,
    bundle.campaign.active_leaf_turn_id,
    setNextTurnRouteOverride,
    setReleaseStickyRoutePending,
  ]);

  useOverlayBackHandler({
    id: "gm-talk-drawer",
    isOpen: gmTalk.isOpen,
    priority: 1,
    onClose: gmTalk.minimize,
  });

  const openWithChapterRef = useRef(gmTalk.openWithChapter);
  openWithChapterRef.current = gmTalk.openWithChapter;
  const onConsumeGmChapterLaunchRef = useRef(onConsumeGmChapterLaunch);
  onConsumeGmChapterLaunchRef.current = onConsumeGmChapterLaunch;

  useEffect(() => {
    if (!pendingGmChapterLaunch) return;
    openWithChapterRef.current({
      id: pendingGmChapterLaunch.chapterId,
      chapter_number: pendingGmChapterLaunch.chapterNumber,
      title: pendingGmChapterLaunch.title,
    });
    onConsumeGmChapterLaunchRef.current?.();
  }, [pendingGmChapterLaunch]);

  useOverlayBackHandler({
    id: "agent-changes-modal",
    isOpen: Boolean(activeAgentModal),
    priority: 5,
    onClose: () => setActiveAgentModal(null),
  });

  useOverlayBackHandler({
    id: "context-health-modal",
    isOpen: isContextHealthOpen,
    priority: 5,
    onClose: () => {
      setIsContextHealthOpen(false);
      setInspectedTelemetryTurnId(null);
      setContextHealthInitialTab("telemetry");
    },
  });

  useEffect(() => {
    if (!contextHealthRequest) return;
    setInspectedTelemetryTurnId(null);
    setContextHealthInitialTab(contextHealthRequest.tab);
    setIsContextHealthOpen(true);
  }, [
    contextHealthRequest,
    setContextHealthInitialTab,
    setInspectedTelemetryTurnId,
    setIsContextHealthOpen,
  ]);

  // Clicking outside the GM slide-out and reused composer minimizes GM Talk
  const {
    isOpen: gmTalkIsOpen,
    isClosing: gmTalkIsClosing,
    mentionPopoverOpen: gmMentionPopoverOpen,
    minimize: minimizeGmTalk,
    dismissMentionPopover: dismissGmMentionPopover,
  } = gmTalk;

  useEffect(() => {
    if (!gmTalkIsOpen || gmTalkIsClosing) return;

    const handleDocMouseDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (gmDrawerRef.current?.contains(target)) return;
      if (composerBarRef.current?.contains(target)) return;
      if (target instanceof Element && target.closest(".modal-backdrop")) return;
      minimizeGmTalk();
    };

    const handleDocKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (
        document.activeElement instanceof Element &&
        document.activeElement.closest(".modal-backdrop")
      ) {
        return;
      }
      if (gmMentionPopoverOpen) {
        e.preventDefault();
        dismissGmMentionPopover();
        return;
      }
      e.preventDefault();
      minimizeGmTalk();
    };

    document.addEventListener("mousedown", handleDocMouseDown);
    document.addEventListener("keydown", handleDocKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleDocMouseDown);
      document.removeEventListener("keydown", handleDocKeyDown);
    };
  }, [
    gmTalkIsOpen,
    gmTalkIsClosing,
    gmMentionPopoverOpen,
    minimizeGmTalk,
    dismissGmMentionPopover,
    gmDrawerRef,
    composerBarRef,
  ]);

  // Top-bar World Clock & Turn bezel state
  const worldTimestamp = bundle.current_world_snapshot.world_timestamp;
  const clockParts = useMemo(
    () => splitWorldClockDisplay(worldTimestamp),
    [worldTimestamp]
  );
  const [clockAdvanceFlash, setClockAdvanceFlash] = useState(false);
  const prevClockRef = useRef<{ campaignId: string; timestamp: string }>({
    campaignId: bundle.campaign.id,
    timestamp: worldTimestamp,
  });

  useEffect(() => {
    const prev = prevClockRef.current;
    prevClockRef.current = {
      campaignId: bundle.campaign.id,
      timestamp: worldTimestamp,
    };
    if (
      prev.campaignId === bundle.campaign.id &&
      prev.timestamp !== worldTimestamp
    ) {
      setClockAdvanceFlash(true);
      const timer = window.setTimeout(() => setClockAdvanceFlash(false), 900);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [bundle.campaign.id, worldTimestamp]);

  // When a new turn is committed, collapse all past description cards
  useEffect(() => {
    setArrivalManualOverrides({});
  }, [lastTurnId, setArrivalManualOverrides]);

  // Collapse all closed chapters by default when opening or switching campaigns
  useEffect(() => {
    setExpandedChapterIds({});
  }, [bundle.campaign.id, setExpandedChapterIds]);

  // Scroll to a targeted turn card (from Story -> Branch Graph Zoom / Timeline Switch)
  const branchScrollContextRef = useRef({
    treeNodes: getActiveBranchTreeNodes(bundle),
    chapters: bundle.chapters,
  });
  branchScrollContextRef.current = {
    treeNodes: getActiveBranchTreeNodes(bundle),
    chapters: bundle.chapters,
  };

  useEffect(() => {
    if (!scrollTargetTurn) return;
    let cancelled = false;
    let scrollTimer: number | undefined;
    let rafId: number | undefined;
    let highlightTimer: number | undefined;
    const targetId = scrollTargetTurn.turnId;

    const scrollToCard = () => {
      if (cancelled) return;
      const feed = turnFeedRef.current;
      if (!feed) return;
      const cards = Array.from(
        feed.querySelectorAll<HTMLElement>("[data-turn-id]")
      );
      const el = cards.find(
        (node) => node.getAttribute("data-turn-id") === targetId
      );
      if (el && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    };

    const run = async () => {
      if (ensureTurnLoaded) {
        await ensureTurnLoaded(targetId);
      } else {
        const { treeNodes, chapters } = branchScrollContextRef.current;
        const containingChapter = findChapterForTurnIdInTree(
          treeNodes,
          chapters,
          targetId
        );
        if (containingChapter) {
          setExpandedChapterIds((prev) =>
            prev[containingChapter.id]
              ? prev
              : { ...prev, [containingChapter.id]: true }
          );
        }
      }
      if (cancelled) return;

      if (scrollTargetTurn.highlight !== false) {
        setHighlightedTurnId(targetId);
        highlightTimer = window.setTimeout(() => {
          setHighlightedTurnId((curr) => (curr === targetId ? null : curr));
        }, 1700);
      }

      if (typeof window.requestAnimationFrame === "function") {
        rafId = window.requestAnimationFrame(() => {
          scrollTimer = window.setTimeout(scrollToCard, 0);
        });
      } else {
        scrollTimer = window.setTimeout(scrollToCard, 0);
      }
    };

    void run();

    return () => {
      cancelled = true;
      if (rafId !== undefined) window.cancelAnimationFrame(rafId);
      if (scrollTimer !== undefined) window.clearTimeout(scrollTimer);
      if (highlightTimer !== undefined) window.clearTimeout(highlightTimer);
    };
  }, [
    scrollTargetTurn,
    ensureTurnLoaded,
    setExpandedChapterIds,
    setHighlightedTurnId,
    turnFeedRef,
  ]);

  // Focus composer after branching from Story -> Branch Graph
  useEffect(() => {
    if (!focusComposerNonce) return;
    handleCancelEditRef.current();
    const timer = window.setTimeout(() => {
      textareaRef.current?.focus();
      textareaRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [focusComposerNonce, handleCancelEditRef, textareaRef]);

  const resetMagicWandRef = useRef(resetMagicWand);
  resetMagicWandRef.current = resetMagicWand;
  const clearProseGuidanceRef = useRef(clearProseGuidance);
  clearProseGuidanceRef.current = clearProseGuidance;
  const branchTurnIdKey = lastBranchTurn?.id ?? null;

  useEffect(() => {
    void bundle.campaign.id;
    void branchTurnIdKey;
    setEditingTurn(null);
    stashedDraftRef.current = null;
    setActiveSlash(null);
    setSlashCursorPos(0);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    setActivePopover("none");
    setActiveTray("none");
    setStagedChoices({});
    clearProseGuidanceRef.current();
    setOpenTurnPopover(null);
    resetMagicWandRef.current();
  }, [
    bundle.campaign.id,
    branchTurnIdKey,
    setActivePopover,
    setActiveSlash,
    setActiveTray,
    setEditingTurn,
    setOpenTurnPopover,
    setSlashCursorPos,
    setSlashPickerDismissed,
    setStagedChoices,
    setSubmitSlashError,
    stashedDraftRef,
  ]);

  useEffect(() => {
    setShowJumpToLatest(false);
  }, [bundle.campaign.id, setShowJumpToLatest]);

  return {
    worldTimestamp,
    clockParts,
    clockAdvanceFlash,
    openCognitionIds,
    openMemoryIds,
    arrivalManualOverrides,
    handleToggleArrivalCard,
    toggleCognition,
    toggleMemories,
  };
}
