import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CampaignChapterRecord,
  CampaignRecord,
  CampaignStateBundle,
  CodexFocusRequest,
  ContextHealthRequest,
  MechanicsTopicId,
  PendingChapterStreamRequest,
  PendingGmChapterLaunch,
  ScrollTargetTurnRequest,
  StoryModalTab,
  WorldRecord,
  WorldTab,
} from "../types";
import type { useNavigationHistory } from "../providers/NavigationHistoryContext";
import { buildMechanicsGuideFocusRequest } from "../utils/appShellHelpers";
import type { useResponsiveCampaignLayout } from "./useResponsiveCampaignLayout";
import { useOverlayBackHandler } from "./useOverlayBackHandler";

export interface UseCampaignShellModalsParams {
  bundle: CampaignStateBundle | null;
  campaignWorld: WorldRecord | null;
  isStreaming: boolean;
  setPendingLocationOverrideId: (id: string | null) => void;
  handleCheckoutTurn: (turnId: string) => Promise<void> | void;
  showNotesFlyout: boolean;
  setShowNotesFlyout: React.Dispatch<React.SetStateAction<boolean>>;
  layout: ReturnType<typeof useResponsiveCampaignLayout>;
  nav: ReturnType<typeof useNavigationHistory>;
}

export function useCampaignShellModals({
  bundle,
  campaignWorld,
  isStreaming,
  setPendingLocationOverrideId,
  handleCheckoutTurn,
  showNotesFlyout,
  setShowNotesFlyout,
  layout,
  nav,
}: UseCampaignShellModalsParams) {
  const [campaignWorldSheetTab, setCampaignWorldSheetTab] =
    useState<WorldTab | null>(null);
  const [codexFocusRequest, setCodexFocusRequest] =
    useState<CodexFocusRequest | null>(null);
  const codexFocusNonceRef = useRef(0);
  const [storyModalTab, setStoryModalTab] = useState<StoryModalTab | null>(null);
  const [storyInitialChapterId, setStoryInitialChapterId] =
    useState<string | null>(null);
  const [contextHealthRequest, setContextHealthRequest] =
    useState<ContextHealthRequest | null>(null);
  const [pendingChapterStream, setPendingChapterStream] =
    useState<PendingChapterStreamRequest | null>(null);
  const [chapterCreateTargetTurnId, setChapterCreateTargetTurnId] =
    useState<string | null>(null);
  const [scrollTargetTurn, setScrollTargetTurn] =
    useState<ScrollTargetTurnRequest | null>(null);
  const [focusComposerNonce, setFocusComposerNonce] = useState(0);
  const [isPartyModalOpen, setIsPartyModalOpen] = useState(false);
  const [partyModalFocusPartyId, setPartyModalFocusPartyId] = useState<string | null>(null);
  const [partyModalFocusNonce, setPartyModalFocusNonce] = useState(0);
  const [isAddCharacterModalOpen, setIsAddCharacterModalOpen] = useState(false);
  const [exportingCampaign, setExportingCampaign] =
    useState<CampaignRecord | null>(null);
  const [isSaveWorldModalOpen, setIsSaveWorldModalOpen] = useState(false);
  const [dismissFullMapNonce, setDismissFullMapNonce] = useState(0);
  const [dirtyChapterId, setDirtyChapterId] = useState<string | null>(null);
  const [pendingGmChapterLaunch, setPendingGmChapterLaunch] =
    useState<PendingGmChapterLaunch | null>(null);
  const gmChapterLaunchNonceRef = useRef(0);

  // Register campaign-level ephemeral overlays & mobile/tablet drawers with browser Back stack.
  useOverlayBackHandler({
    id:
      layout.activeOverlayDrawer === "left"
        ? "drawer-sidebar"
        : "drawer-inspector",
    isOpen: Boolean(bundle && layout.activeOverlayDrawer !== "none"),
    onClose: layout.closeOverlays,
  });

  useOverlayBackHandler({
    id: "notes-flyout",
    isOpen: showNotesFlyout,
    priority: 2,
    onClose: () => setShowNotesFlyout(false),
  });

  useOverlayBackHandler({
    id: "story-modal",
    isOpen: Boolean(bundle && storyModalTab !== null),
    onClose: () => {
      setStoryModalTab(null);
      setStoryInitialChapterId(null);
      setPendingChapterStream(null);
    },
  });

  useOverlayBackHandler({
    id: "party-modal",
    isOpen: Boolean(bundle && campaignWorld && isPartyModalOpen),
    onClose: () => setIsPartyModalOpen(false),
  });

  useOverlayBackHandler({
    id: "add-character-modal",
    isOpen: Boolean(bundle && campaignWorld && isAddCharacterModalOpen),
    priority: 3,
    onClose: () => setIsAddCharacterModalOpen(false),
  });

  useOverlayBackHandler({
    id: "export-campaign-modal",
    isOpen: Boolean(exportingCampaign),
    onClose: () => setExportingCampaign(null),
  });

  useEffect(() => {
    nav.setRouteGuard(
      bundle && isStreaming
        ? {
            isBlocked: true,
            guard: {
              title: "Leave active campaign?",
              message:
                "A turn is currently streaming. Leaving now will return to the Home screen and interrupt the live stream view.",
              confirmLabel: "Leave Campaign",
              cancelLabel: "Stay in Campaign",
            },
          }
        : null
    );
    return () => nav.setRouteGuard(null);
  }, [nav, bundle, isStreaming]);

  const { activeOverlayDrawer, closeOverlays } = layout;

  const handleOpenMechanicsGuide = useCallback(
    (topicId: MechanicsTopicId) => {
      closeOverlays();
      setStoryModalTab(null);
      setIsPartyModalOpen(false);
      setCodexFocusRequest(
        buildMechanicsGuideFocusRequest(topicId, ++codexFocusNonceRef.current)
      );
      setCampaignWorldSheetTab("codex");
    },
    [closeOverlays]
  );

  // Close overlay drawer automatically when NotesFlyout opens on tablet/mobile.
  useEffect(() => {
    if (showNotesFlyout && activeOverlayDrawer !== "none") {
      closeOverlays();
    }
  }, [showNotesFlyout, activeOverlayDrawer, closeOverlays]);

  const resetCampaignUiState = useCallback(() => {
    setPendingLocationOverrideId(null);
    setCampaignWorldSheetTab(null);
    setCodexFocusRequest(null);
    setStoryModalTab(null);
    setStoryInitialChapterId(null);
    setPendingChapterStream(null);
    setChapterCreateTargetTurnId(null);
    setContextHealthRequest(null);
    setScrollTargetTurn(null);
    setIsPartyModalOpen(false);
    setExportingCampaign(null);
    setIsSaveWorldModalOpen(false);
    setDirtyChapterId(null);
    setPendingGmChapterLaunch(null);
    closeOverlays();
  }, [closeOverlays, setPendingLocationOverrideId]);

  const handleZoomToStoryTurn = useCallback((turnId: string) => {
    setStoryModalTab(null);
    setScrollTargetTurn({ turnId, nonce: Date.now(), highlight: true });
  }, []);

  const handleSwitchStoryTimeline = useCallback(
    async (tipTurnId: string) => {
      await handleCheckoutTurn(tipTurnId);
      setStoryModalTab(null);
      setScrollTargetTurn({
        turnId: tipTurnId,
        nonce: Date.now(),
        highlight: false,
      });
    },
    [handleCheckoutTurn]
  );

  const handleBranchFromStoryTurn = useCallback(
    async (turnId: string) => {
      await handleCheckoutTurn(turnId);
      setStoryModalTab(null);
      setFocusComposerNonce((n) => n + 1);
    },
    [handleCheckoutTurn]
  );

  const nextCodexFocusNonce = useCallback(
    () => ++codexFocusNonceRef.current,
    []
  );

  const handleOpenPartyModal = useCallback(
    (focusPartyId?: string) => {
      closeOverlays();
      setCampaignWorldSheetTab(null);
      setCodexFocusRequest(null);
      setPartyModalFocusPartyId(focusPartyId ?? null);
      setPartyModalFocusNonce((n) => n + 1);
      setIsPartyModalOpen(true);
    },
    [closeOverlays]
  );

  const handleOpenCharacterSchedule = useCallback(
    (characterId: string) => {
      closeOverlays();
      setIsPartyModalOpen(false);
      setCodexFocusRequest({
        kind: "character",
        characterId,
        initialSubtab: "schedule",
        nonce: ++codexFocusNonceRef.current,
      });
      setCampaignWorldSheetTab("codex");
    },
    [closeOverlays]
  );

  const handleOpenStoryMajorEventInCodex = useCallback(
    (target: {
      scope: "world" | "location";
      loreNodeId: string | null;
      locationId: string | null;
    }) => {
      closeOverlays();
      setStoryModalTab(null);
      setStoryInitialChapterId(null);
      setPendingChapterStream(null);
      const returnTarget = {
        kind: "story_major_events" as const,
        label: "Story · Major Events",
      };
      if (target.scope === "location" && target.locationId) {
        setCodexFocusRequest({
          kind: "location",
          locationId: target.locationId,
          loreId: target.loreNodeId ?? undefined,
          returnTarget,
          nonce: ++codexFocusNonceRef.current,
        });
        setCampaignWorldSheetTab("codex");
        return;
      }
      if (target.loreNodeId) {
        setCodexFocusRequest({
          kind: "lore",
          loreId: target.loreNodeId,
          returnTarget,
          nonce: ++codexFocusNonceRef.current,
        });
        setCampaignWorldSheetTab("codex");
      }
    },
    [closeOverlays]
  );

  const launchGmForChapter = useCallback(
    (chapter: CampaignChapterRecord) => {
      closeOverlays();
      setStoryModalTab(null);
      setStoryInitialChapterId(null);
      setPendingChapterStream(null);
      setDirtyChapterId(null);
      setPendingGmChapterLaunch({
        chapterId: chapter.id,
        chapterNumber: chapter.chapter_number,
        title: chapter.title,
        nonce: ++gmChapterLaunchNonceRef.current,
      });
    },
    [closeOverlays]
  );

  const handleReturnToStoryMajorEvents = useCallback(() => {
    setCampaignWorldSheetTab(null);
    setCodexFocusRequest(null);
    setStoryModalTab("major_events");
  }, []);

  return {
    campaignWorldSheetTab,
    setCampaignWorldSheetTab,
    codexFocusRequest,
    setCodexFocusRequest,
    nextCodexFocusNonce,
    storyModalTab,
    setStoryModalTab,
    storyInitialChapterId,
    setStoryInitialChapterId,
    contextHealthRequest,
    setContextHealthRequest,
    pendingChapterStream,
    setPendingChapterStream,
    chapterCreateTargetTurnId,
    setChapterCreateTargetTurnId,
    scrollTargetTurn,
    setScrollTargetTurn,
    focusComposerNonce,
    setFocusComposerNonce,
    isPartyModalOpen,
    setIsPartyModalOpen,
    partyModalFocusPartyId,
    partyModalFocusNonce,
    handleOpenPartyModal,
    handleOpenCharacterSchedule,
    handleOpenStoryMajorEventInCodex,
    handleReturnToStoryMajorEvents,
    isAddCharacterModalOpen,
    setIsAddCharacterModalOpen,
    exportingCampaign,
    setExportingCampaign,
    isSaveWorldModalOpen,
    setIsSaveWorldModalOpen,
    dismissFullMapNonce,
    setDismissFullMapNonce,
    dirtyChapterId,
    setDirtyChapterId,
    pendingGmChapterLaunch,
    setPendingGmChapterLaunch,
    launchGmForChapter,
    resetCampaignUiState,
    handleOpenMechanicsGuide,
    handleZoomToStoryTurn,
    handleSwitchStoryTimeline,
    handleBranchFromStoryTurn,
  };
}
