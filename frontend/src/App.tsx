import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  setOnUnauthorizedHandler,
  setStoredSessionToken,
} from "./api";
import {
  AuthScreen,
  InitialSetupScreen,
} from "./components/AuthModals";
import { ChatStage } from "./components/ChatStage";
import type { ContextHealthTab } from "./components/chat/ContextHealthModal";
import { type DeleteTarget } from "./components/DeleteConfirmationModal";
import { AddCampaignCharacterModal } from "./components/inspector/AddCampaignCharacterModal";
import { LiveInspector } from "./components/LiveInspector";
import { HomeScreen } from "./components/HomeScreen";
import { AppSidebar } from "./components/AppSidebar";
import { AppModals, type SeedUpdateTarget } from "./components/AppModals";
import { NotesFlyout } from "./components/NotesDrawer";
import {
  WorldInspectorModal,
  type WorldTab,
} from "./components/world/WorldInspectorModal";
import type { CodexFocusRequest } from "./components/world/WorldCodexTab";
import { PartyManagementModal } from "./components/party/PartyManagementModal";
import { StoryModal, type StoryModalTab } from "./components/story/StoryModal";
import { ChapterCreateModal } from "./components/story/ChapterCreateModal";
import type { PendingChapterStreamRequest } from "./components/story/StoryChaptersTab";
import { ExportCampaignModal } from "./components/ExportCampaignModal";
import { countVisibleTimelines } from "./components/story/branchGraphLayout";
import { buildCampaignCharacterEntries } from "./components/world/codexHelpers";
import { LocalRelayProvider } from "./providers/LocalRelayContext";
import {
  NavigationHistoryProvider,
  useNavigationHistory,
} from "./providers/NavigationHistoryContext";

const EMPTY_STRING_ARRAY: string[] = [];
import { ThemeProvider } from "./providers/ThemeContext";
import type { ProfileInitialTab } from "./utils/profilePreferences";
import {
  applyThemeToDocument,
  BUILTIN_SCIFI_FALLBACK,
  clearCachedTheme,
} from "./utils/themeRuntime";
import { NavigationGuardModal } from "./components/shared/NavigationGuardModal";
import { PwaUpdateBanner } from "./components/shared/PwaUpdateBanner";
import { ServerUnreachableScreen } from "./components/shared/ServerUnreachableScreen";
import { useCampaignTurnActions } from "./hooks/useCampaignTurnActions";
import { useOverlayBackHandler } from "./hooks/useOverlayBackHandler";
import { usePwaLifecycle } from "./hooks/usePwaLifecycle";
import { useResponsiveCampaignLayout } from "./hooks/useResponsiveCampaignLayout";
import { getShellClassNames } from "./utils/campaignLayout";
import { slugifyTag } from "./utils/noteSearch";
import { formatPartyActionTurnMessage } from "./utils/partyCommand";
import { getActiveParties } from "./utils/partyHelpers";
import {
  formatServerUnreachableDetail,
  isServerUnreachableError,
} from "./utils/serverReachability";
import {
  buildWebGpuSystemSettingsSwitchPayload,
  buildWebGpuUserProfileSwitchPayload,
  computeWebGpuEditPermissions,
} from "./utils/webgpuProfileSwitch";
import {
  AddCampaignCharacterPayload,
  AppRoute,
  AppSettings,
  AuthSessionResponse,
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  MechanicsTopicId,
  PersonaRecord,
  ProfileModelSettingsResponse,
  PublicAdminMessage,
  UserNote,
  UserProfile,
  WorldRecord,
} from "./types";

const AppShell: React.FC = () => {
  const nav = useNavigationHistory();
  const pwa = usePwaLifecycle();
  const [authChecking, setAuthChecking] = useState(true);
  const [serverUnreachable, setServerUnreachable] = useState<string | null>(null);
  const [retryingConnection, setRetryingConnection] = useState(false);
  const [workspaceLoaded, setWorkspaceLoaded] = useState(false);
  const [routeNotice, setRouteNotice] = useState<string | null>(null);
  const campaignLoadSeqRef = useRef(0);
  const [setupRequired, setSetupRequired] = useState(false);
  const [singleUserMode, setSingleUserMode] = useState(false);
  const [allowSelfRegistration, setAllowSelfRegistration] = useState(true);
  const [inactiveUserPurgeDays, setInactiveUserPurgeDays] = useState<number | null>(null);
  const [loginMessages, setLoginMessages] = useState<PublicAdminMessage[]>([]);
  const [homeMessages, setHomeMessages] = useState<PublicAdminMessage[]>([]);
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showAdminModal, setShowAdminModal] = useState(false);
  const [profileInitialTab, setProfileInitialTab] =
    useState<ProfileInitialTab>("preferences");
  const [profileInitialSubTab, setProfileInitialSubTab] = useState<
    "behavior" | "prompts" | "models" | "providers" | undefined
  >(undefined);
  const [adminInitialTab, setAdminInitialTab] = useState<
    "users" | "providers" | "models" | "prompts" | "server" | "communication"
  >("users");
  const [profileInitialOpenWizard, setProfileInitialOpenWizard] = useState(false);
  const [adminInitialOpenWizard, setAdminInitialOpenWizard] = useState(false);
  const [profileModels, setProfileModels] =
    useState<ProfileModelSettingsResponse | null>(null);

  const [campaigns, setCampaigns] = useState<CampaignRecord[]>([]);
  const [worlds, setWorlds] = useState<WorldRecord[]>([]);
  const [characters, setCharacters] = useState<CharacterRecord[]>([]);
  const [personas, setPersonas] = useState<PersonaRecord[]>([]);
  const [bundle, setBundle] = useState<CampaignStateBundle | null>(null);
  const [campaignWorld, setCampaignWorld] = useState<WorldRecord | null>(null);
  const [campaignCharacter, setCampaignCharacter] =
    useState<CharacterRecord | null>(null);
  const [activeWorld, setActiveWorld] = useState<WorldRecord | null>(null);
  const [activeCharacter, setActiveCharacter] = useState<CharacterRecord | null>(
    null
  );
  const [activePersona, setActivePersona] = useState<PersonaRecord | null>(null);
  const [inspectingCharacter, setInspectingCharacter] =
    useState<CharacterRecord | null>(null);
  const [inspectingWorld, setInspectingWorld] = useState<WorldRecord | null>(
    null
  );
  const [seedUpdateTarget, setSeedUpdateTarget] =
    useState<SeedUpdateTarget | null>(null);
  const [seedUpdateBusy, setSeedUpdateBusy] = useState(false);
  const [seedUpdateError, setSeedUpdateError] = useState<string | null>(null);
  const [seedUpdateRevision, setSeedUpdateRevision] = useState(0);
  const [campaignWorldSheetTab, setCampaignWorldSheetTab] =
    useState<WorldTab | null>(null);
  const [codexFocusRequest, setCodexFocusRequest] =
    useState<CodexFocusRequest | null>(null);
  const codexFocusNonceRef = useRef(0);
  const [storyModalTab, setStoryModalTab] = useState<StoryModalTab | null>(null);
  const [storyInitialChapterId, setStoryInitialChapterId] = useState<string | null>(null);
  const [contextHealthRequest, setContextHealthRequest] = useState<{
    tab: ContextHealthTab;
    nonce: number;
  } | null>(null);
  const [pendingChapterStream, setPendingChapterStream] =
    useState<PendingChapterStreamRequest | null>(null);
  const [chapterCreateTargetTurnId, setChapterCreateTargetTurnId] = useState<string | null>(null);
  const [scrollTargetTurn, setScrollTargetTurn] = useState<{
    turnId: string;
    nonce: number;
    highlight?: boolean;
  } | null>(null);
  const [focusComposerNonce, setFocusComposerNonce] = useState(0);
  const [isPartyModalOpen, setIsPartyModalOpen] = useState(false);
  const [isAddCharacterModalOpen, setIsAddCharacterModalOpen] = useState(false);
  const [exportingCampaign, setExportingCampaign] =
    useState<CampaignRecord | null>(null);
  const [showPersonaModal, setShowPersonaModal] = useState(false);
  const [editingPersona, setEditingPersona] = useState<PersonaRecord | null>(null);
  const [showNewCampaignModal, setShowNewCampaignModal] = useState(false);
  const [appSettings, setAppSettings] = useState<AppSettings | null>(null);

  const [showCharWizard, setShowCharWizard] = useState(false);
  const [showWorldWizard, setShowWorldWizard] = useState(false);
  const [wizardInitialDraft, setWizardInitialDraft] = useState<any>(null);
  const [wizardInitialWorldDraft, setWizardInitialWorldDraft] = useState<any>(null);
  const [wizardInitialPreassignedId, setWizardInitialPreassignedId] = useState<string | null>(null);
  const [wizardInitialMediaWarning, setWizardInitialMediaWarning] = useState<string | null>(null);

  // User Notes (Player Scratchpad) State
  const [notes, setNotes] = useState<UserNote[]>([]);
  const [showNotesFlyout, setShowNotesFlyout] = useState(false);
  const [showNotesModal, setShowNotesModal] = useState(false);
  const [notesModalInitialId, setNotesModalInitialId] = useState<string | undefined>(undefined);

  const noteContextTags = useMemo(() => {
    const tags: string[] = [];
    if (bundle?.campaign?.name) {
      tags.push(slugifyTag(bundle.campaign.name));
    }
    const worldName = campaignWorld?.name || activeWorld?.name;
    if (worldName) {
      tags.push(slugifyTag(worldName));
    }
    const charName = campaignCharacter?.name || activeCharacter?.name;
    if (charName) {
      tags.push(slugifyTag(charName));
    }
    return Array.from(new Set(tags.filter(Boolean)));
  }, [bundle, campaignWorld, activeWorld, campaignCharacter, activeCharacter]);

  const handleToggleNoteStar = async (note: UserNote) => {
    try {
      const updated = await api.updateNote(note.id, { is_starred: !note.is_starred });
      setNotes((prev) => prev.map((n) => (n.id === note.id ? updated : n)));
    } catch (err) {
      console.error("Failed to toggle note star", err);
    }
  };

  const handleQuickAddNote = async (content: string, title = "", tags: string[] = []) => {
    try {
      const created = await api.createNote({
        title,
        content,
        tags,
        is_starred: false,
      });
      setNotes((prev) => [created, ...prev]);
    } catch (err) {
      console.error("Failed to create quick note", err);
    }
  };

  const handleSaveNote = async (
    noteId: string | null,
    payload: { title: string; content: string; tags: string[]; is_starred: boolean }
  ) => {
    if (noteId) {
      const updated = await api.updateNote(noteId, payload);
      setNotes((prev) => prev.map((n) => (n.id === noteId ? updated : n)));
      return updated;
    } else {
      const created = await api.createNote(payload);
      setNotes((prev) => [created, ...prev]);
      return created;
    }
  };

  const handleDeleteNote = async (noteId: string) => {
    try {
      await api.deleteNote(noteId);
      setNotes((prev) => prev.filter((n) => n.id !== noteId));
    } catch (err) {
      console.error("Failed to delete note", err);
    }
  };

  const handleOpenModelSettings = () => {
    if (currentUser?.role === "admin") {
      setAdminInitialTab("models");
      setShowAdminModal(true);
    } else {
      setProfileInitialTab("models");
      setShowProfileModal(true);
    }
  };

  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const handleConfirmSeedUpdate = async (
    mode: "replace" | "copy_and_update",
    copyName?: string
  ) => {
    if (!seedUpdateTarget) return;
    setSeedUpdateBusy(true);
    setSeedUpdateError(null);
    try {
      if (seedUpdateTarget.kind === "world") {
        const targetId = seedUpdateTarget.world.id;
        const res = await api.updateSeededWorld(targetId, {
          mode,
          copy_name: copyName ?? null,
        });
        const [wList, cList] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(wList);
        setCharacters(cList);
        const nextWorld =
          wList.find((w) => w.id === res.updated_world.id) ?? res.updated_world;
        if (inspectingWorld?.id === targetId) {
          setInspectingWorld(nextWorld);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeWorld?.id === targetId) {
          setActiveWorld(nextWorld);
        }
      } else {
        const targetId = seedUpdateTarget.character.id;
        const res = await api.updateSeededCharacter(targetId, {
          mode,
          copy_name: copyName ?? null,
        });
        const [wList, cList] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(wList);
        setCharacters(cList);
        const nextChar =
          cList.find((c) => c.id === res.updated_character.id) ??
          res.updated_character;
        if (inspectingCharacter?.id === targetId) {
          setInspectingCharacter(nextChar);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeCharacter?.id === targetId) {
          setActiveCharacter(nextChar);
        }
      }
      setSeedUpdateTarget(null);
    } catch (err: any) {
      setSeedUpdateError(err?.message || "Failed to apply built-in update.");
    } finally {
      setSeedUpdateBusy(false);
    }
  };

  const handleDismissSeedUpdate = async () => {
    if (!seedUpdateTarget) return;
    setSeedUpdateBusy(true);
    setSeedUpdateError(null);
    try {
      if (seedUpdateTarget.kind === "world") {
        const targetId = seedUpdateTarget.world.id;
        const updated = await api.dismissWorldSeedUpdate(targetId);
        const wList = await api.listWorlds();
        setWorlds(wList);
        const nextWorld = wList.find((w) => w.id === updated.id) ?? updated;
        if (inspectingWorld?.id === targetId) {
          setInspectingWorld(nextWorld);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeWorld?.id === targetId) {
          setActiveWorld(nextWorld);
        }
      } else {
        const targetId = seedUpdateTarget.character.id;
        const updated = await api.dismissCharacterSeedUpdate(targetId);
        const cList = await api.listCharacters();
        setCharacters(cList);
        const nextChar = cList.find((c) => c.id === updated.id) ?? updated;
        if (inspectingCharacter?.id === targetId) {
          setInspectingCharacter(nextChar);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeCharacter?.id === targetId) {
          setActiveCharacter(nextChar);
        }
      }
      setSeedUpdateTarget(null);
    } catch (err: any) {
      setSeedUpdateError(err?.message || "Failed to skip update.");
    } finally {
      setSeedUpdateBusy(false);
    }
  };

  const {
    isStreaming,
    phase3Progress,
    isPhase4Running,
    phase4ProgressByTurn,
    streamError,
    setStreamError,
    dismissStreamError,
    stopTurnStream,
    pendingLocationOverrideId,
    setPendingLocationOverrideId,
    liveStream,
    handleSendTurn,
    handleRetryPhase5,
    handleOverrideLocation,
    handleOverrideCharacterLocation,
    handleOverrideCharacterPhysicalState,
    handleOverrideCharacterObjective,
    handleOverridePlayerPhysicalState,
    handleCreateNpcParty,
    handleDisbandParty,
    handlePatchPartyMovementPlan,
    handlePatchCharacterMovementPlan,
    handleUpdateCampaignWorldSettings,
    handleUpdateCampaignRoutingMode,
    handleToggleItemEquip,
    handleUpdateCampaignMemories,
    handleSaveCampaignWorldLore,
    handleToggleCampaignLoreReveal,
    handleToggleCampaignEdgeReveal,
    handleUpdateCampaignMajorEvent,
    handleDeleteCampaignMajorEvent,
    handleSaveCampaignLocationLore,
    handleSaveCampaignContainerLore,
    handleSaveCampaignLocationProps,
    handleToggleCampaignPropReveal,
    handleTransferCampaignProp,
    handleSaveCampaignMap,
    handleCheckoutTurn,
    handleDeleteLastTurn,
    handleUpdateTurnBookmark,
    handleSummarizeTurnForBookmark,
  } = useCampaignTurnActions({
    bundle,
    setBundle,
    setCampaignWorld,
  });

  const DEFAULT_PERSONA_STORAGE_KEY = "cybercantina_default_persona_id";

  const handlePanelOpened = useCallback(() => {
    setShowNotesFlyout(false);
  }, []);

  const layout = useResponsiveCampaignLayout({
    hasCampaign: Boolean(bundle),
    hasTopPopoverOpen: showNotesFlyout,
    onPanelOpened: handlePanelOpened,
  });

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
    onClose: () => setStoryModalTab(null),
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

  const handleOpenMechanicsGuide = useCallback(
    (topicId: MechanicsTopicId) => {
      layout.closeOverlays();
      setStoryModalTab(null);
      setIsPartyModalOpen(false);
      setCodexFocusRequest({
        kind: "mechanics",
        topicId,
        returnTarget: null,
        nonce: ++codexFocusNonceRef.current,
      });
      setCampaignWorldSheetTab("codex");
    },
    [layout.closeOverlays]
  );

  // Close overlay drawer automatically when NotesFlyout opens on tablet/mobile.
  useEffect(() => {
    if (showNotesFlyout && layout.activeOverlayDrawer !== "none") {
      layout.closeOverlays();
    }
  }, [showNotesFlyout, layout.activeOverlayDrawer, layout.closeOverlays]);

  const handleSetDefaultPersona = (p: PersonaRecord) => {
    setActivePersona(p);
    try {
      localStorage.setItem(DEFAULT_PERSONA_STORAGE_KEY, p.id);
    } catch {}
  };

  const resetCampaignUiState = useCallback(() => {
    setPendingLocationOverrideId(null);
    setCampaignWorldSheetTab(null);
    setCodexFocusRequest(null);
    setStoryModalTab(null);
    setContextHealthRequest(null);
    setScrollTargetTurn(null);
    setIsPartyModalOpen(false);
    setExportingCampaign(null);
    layout.closeOverlays();
  }, [layout.closeOverlays, setPendingLocationOverrideId]);

  const loadCampaignBundle = useCallback(
    async (
      campaignId: string,
      catalogWorlds?: WorldRecord[],
      catalogCharacters?: CharacterRecord[]
    ) => {
      const seq = ++campaignLoadSeqRef.current;
      resetCampaignUiState();
      const stateBundle = await api.getCampaignState(campaignId);
      if (seq !== campaignLoadSeqRef.current) return;
      const [w, c] = await Promise.all([
        api.getWorld(stateBundle.campaign.world_id),
        api.getCharacter(stateBundle.campaign.character_id),
      ]);
      if (seq !== campaignLoadSeqRef.current) return;
      setBundle(stateBundle);
      setCampaignWorld(w);
      setCampaignCharacter(c);
      const liveWorlds = (catalogWorlds ?? worlds).filter(
        (item) => !item.pending_deletion
      );
      const liveChars = (catalogCharacters ?? characters).filter(
        (item) => !item.pending_deletion
      );
      const nextActiveWorld = !w.pending_deletion
        ? w
        : liveWorlds.find((item) => item.name === w.name) ?? liveWorlds[0] ?? null;
      const nextActiveCharacter = !c.pending_deletion
        ? c
        : liveChars.find((item) => item.name === c.name) ?? liveChars[0] ?? null;
      setActiveWorld(nextActiveWorld);
      setActiveCharacter(nextActiveCharacter);
    },
    [characters, resetCampaignUiState, worlds]
  );

  const openCampaignById = useCallback(
    async (
      campaignId: string,
      catalogWorlds?: WorldRecord[],
      catalogCharacters?: CharacterRecord[]
    ) => {
      try {
        await loadCampaignBundle(campaignId, catalogWorlds, catalogCharacters);
        setRouteNotice(null);
      } catch {
        setBundle(null);
        setCampaignWorld(null);
        setCampaignCharacter(null);
        setRouteNotice("That campaign could not be found or is no longer available.");
        nav.replaceRoute({ kind: "home" });
      }
    },
    [loadCampaignBundle, nav]
  );

  const launchCreatedCampaign = useCallback(
    (
      newBundle: CampaignStateBundle,
      targetWorld: WorldRecord,
      targetChar: CharacterRecord,
      targetPersona?: PersonaRecord | null
    ) => {
      campaignLoadSeqRef.current += 1;
      resetCampaignUiState();
      setBundle(newBundle);
      setCampaignWorld(targetWorld);
      setCampaignCharacter(targetChar);
      setActiveWorld(targetWorld);
      setActiveCharacter(targetChar);
      if (targetPersona) {
        setActivePersona(targetPersona);
      }
      setRouteNotice(null);
      nav.navigateTo({ kind: "campaign", campaignId: newBundle.campaign.id });
    },
    [nav, resetCampaignUiState]
  );

  const storyMetrics = useMemo(() => {
    if (!bundle) {
      return { timelineCount: 0, chapterCount: 0, storyAttention: false };
    }
    const lastTurn =
      bundle.active_branch_turns[bundle.active_branch_turns.length - 1];
    const storyAttention = Boolean(
      lastTurn?.post_turn?.major_event && !lastTurn.post_turn.major_event.deleted
    );
    const timelineCount = countVisibleTimelines(
      bundle.all_turn_nodes,
      bundle.active_branch_turns,
      bundle.campaign.active_leaf_turn_id
    );
    const chapterCount = bundle.chapters?.length ?? 0;
    return { timelineCount, chapterCount, storyAttention };
  }, [bundle]);

  const handleZoomToStoryTurn = useCallback((turnId: string) => {
    setStoryModalTab(null);
    setScrollTargetTurn({ turnId, nonce: Date.now(), highlight: true });
  }, []);

  const handleSwitchStoryTimeline = useCallback(
    async (tipTurnId: string) => {
      await handleCheckoutTurn(tipTurnId);
      setStoryModalTab(null);
      setScrollTargetTurn({ turnId: tipTurnId, nonce: Date.now(), highlight: false });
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

  const handleCloseCampaign = () => {
    campaignLoadSeqRef.current += 1;
    resetCampaignUiState();
    setBundle(null);
    setCampaignWorld(null);
    setCampaignCharacter(null);
    nav.navigateTo({ kind: "home" });
  };

  const refreshHomeMessages = async () => {
    try {
      const msgs = await api.getHomeMessages();
      setHomeMessages(msgs);
    } catch {
      setHomeMessages([]);
    }
  };

  const loadWorkspaceData = async (targetRoute?: AppRoute) => {
    const [camps, wList, cList, cfg, userNotes, personaList, profModels, homeMsgs] = await Promise.all([
      api.listCampaigns(),
      api.listWorlds(),
      api.listCharacters(),
      api.getSettings(),
      api.listNotes().catch(() => [] as UserNote[]),
      api.listPersonas().catch(() => [] as PersonaRecord[]),
      api.getProfileModels().catch(() => null),
      api.getHomeMessages().catch(() => [] as PublicAdminMessage[]),
    ]);
    setHomeMessages(homeMsgs);
    setCampaigns(camps);
    setWorlds(wList);
    setCharacters(cList);
    setAppSettings(cfg);
    setProfileModels(profModels);
    setNotes(userNotes);
    setPersonas(personaList);
    const storedPersonaId = localStorage.getItem(DEFAULT_PERSONA_STORAGE_KEY);
    const matchedDefault = storedPersonaId
      ? personaList.find((p) => p.id === storedPersonaId)
      : null;
    setActivePersona(matchedDefault || personaList[0] || null);
    setActiveWorld(wList[0] ?? null);
    setActiveCharacter(cList[0] ?? null);

    const routeToLoad = targetRoute ?? nav.getCurrentRoute();
    if (routeToLoad.kind === "campaign") {
      await openCampaignById(routeToLoad.campaignId, wList, cList);
    } else {
      setBundle(null);
      setCampaignWorld(null);
      setCampaignCharacter(null);
    }
    setWorkspaceLoaded(true);
  };

  const refreshAuthStatus = async () => {
    const status = await api.getAuthStatus();
    setSetupRequired(status.setup_required);
    setSingleUserMode(status.single_user_mode);
    setAllowSelfRegistration(status.allow_self_registration ?? true);
    setInactiveUserPurgeDays(status.inactive_user_purge_days ?? null);
    setLoginMessages(status.login_messages ?? []);
    if (status.single_user_mode) {
      setHomeMessages([]);
    }
    setCurrentUser(status.user ?? null);
    return status;
  };

  const bootstrapSession = useCallback(async () => {
    setRetryingConnection(true);
    try {
      const status = await refreshAuthStatus();
      setServerUnreachable(null);
      if (status.authenticated && status.user) {
        await loadWorkspaceData();
      }
    } catch (err) {
      if (isServerUnreachableError(err)) {
        setServerUnreachable(
          formatServerUnreachableDetail(err) ?? "Unable to connect to the server."
        );
      } else {
        setServerUnreachable(null);
      }
    } finally {
      setAuthChecking(false);
      setRetryingConnection(false);
    }
  }, []);

  useEffect(() => {
    setOnUnauthorizedHandler(() => {
      campaignLoadSeqRef.current += 1;
      setWorkspaceLoaded(false);
      setCurrentUser(null);
      setBundle(null);
      setCampaignWorld(null);
      setCampaignCharacter(null);
      setShowProfileModal(false);
      setShowAdminModal(false);
    });
    void bootstrapSession();
  }, [bootstrapSession]);

  // Synchronize browser Back/Forward route transitions with loaded campaign state.
  useEffect(() => {
    if (!workspaceLoaded || !currentUser || authChecking || setupRequired) {
      return;
    }
    if (nav.route.kind === "home") {
      campaignLoadSeqRef.current += 1;
      if (bundle !== null) {
        resetCampaignUiState();
        setBundle(null);
        setCampaignWorld(null);
        setCampaignCharacter(null);
      }
      return;
    }
    if (bundle?.campaign.id !== nav.route.campaignId) {
      void openCampaignById(nav.route.campaignId);
    }
  }, [
    authChecking,
    bundle,
    currentUser,
    nav.route,
    openCampaignById,
    resetCampaignUiState,
    setupRequired,
    workspaceLoaded,
  ]);

  const handleAuthenticated = async (session: AuthSessionResponse) => {
    setSetupRequired(false);
    setSingleUserMode(session.single_user_mode);
    setCurrentUser(session.user);
    await loadWorkspaceData(nav.getCurrentRoute());
  };

  const handleLogout = async () => {
    campaignLoadSeqRef.current += 1;
    setWorkspaceLoaded(false);
    clearCachedTheme(currentUser?.id);
    applyThemeToDocument(BUILTIN_SCIFI_FALLBACK);
    await api.logout();
    const status = await refreshAuthStatus();
    if (!status.authenticated) {
      setCurrentUser(null);
      setBundle(null);
      setCampaignWorld(null);
      setCampaignCharacter(null);
      setCampaigns([]);
      setWorlds([]);
      setCharacters([]);
      setPersonas([]);
      setActivePersona(null);
      setNotes([]);
      setRouteNotice(null);
      nav.replaceRoute({ kind: "home" });
    }
  };

  const handleAccountDeleted = async () => {
    campaignLoadSeqRef.current += 1;
    setWorkspaceLoaded(false);
    setShowProfileModal(false);
    setShowAdminModal(false);
    setStoredSessionToken(null);
    setCurrentUser(null);
    setBundle(null);
    setCampaignWorld(null);
    setCampaignCharacter(null);
    setCampaigns([]);
    setWorlds([]);
    setCharacters([]);
    setPersonas([]);
    setActivePersona(null);
    setNotes([]);
    setRouteNotice(null);
    nav.replaceRoute({ kind: "home" });
    setNotes([]);
    try {
      await api.logout();
    } catch {
      // ignore errors
    }
    const status = await api.getAuthStatus();
    setSetupRequired(status.setup_required);
    setSingleUserMode(status.single_user_mode);
    setCurrentUser(null);
  };

  const handleRequestDeleteCharacter = (
    e: React.MouseEvent | undefined,
    char: CharacterRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) =>
      (c.participant_character_ids ?? [c.character_id]).includes(char.id)
    );
    setDeleteTarget({
      kind: "character",
      character: char,
      campaignsUsing: using,
    });
  };

  const handleRequestDeleteWorld = async (
    e: React.MouseEvent | undefined,
    world: WorldRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) => c.world_id === world.id);
    let siblingMediaCampaignsCount = 0;
    let mediaCount = (world.media ?? []).length;
    try {
      const impact = await api.getWorldDeleteImpact(world.id);
      siblingMediaCampaignsCount = impact.sibling_campaigns_sharing_media || 0;
      mediaCount = impact.media_count ?? mediaCount;
    } catch {
      // Fallback to local metadata if impact check fails
    }
    setDeleteTarget({
      kind: "world",
      world,
      campaignsUsing: using,
      siblingMediaCampaignsCount,
      mediaCount,
    });
  };

  const handleRequestDeletePersona = (
    e: React.MouseEvent | undefined,
    persona: PersonaRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) => c.persona_id === persona.id);
    setDeleteTarget({
      kind: "persona",
      persona,
      campaignsUsing: using,
    });
  };

  const handleRequestDeleteCampaign = (
    e: React.MouseEvent | undefined,
    camp: CampaignRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    setDeleteTarget({
      kind: "campaign",
      campaign: camp,
    });
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setIsDeleting(true);
    try {
      if (deleteTarget.kind === "character") {
        await api.deleteCharacter(deleteTarget.character.id);
        const updatedChars = await api.listCharacters();
        setCharacters(updatedChars);
        if (activeCharacter?.id === deleteTarget.character.id) {
          setActiveCharacter(updatedChars[0] ?? null);
        }
      } else if (deleteTarget.kind === "world") {
        await api.deleteWorld(deleteTarget.world.id);
        const [updatedWorlds, updatedChars] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(updatedWorlds);
        setCharacters(updatedChars);
        if (activeWorld?.id === deleteTarget.world.id) {
          setActiveWorld(updatedWorlds[0] ?? null);
        }
      } else if (deleteTarget.kind === "persona") {
        await api.deletePersona(deleteTarget.persona.id);
        const updatedPersonas = await api.listPersonas();
        setPersonas(updatedPersonas);
        if (activePersona?.id === deleteTarget.persona.id) {
          const nextDefault = updatedPersonas[0] ?? null;
          if (nextDefault) {
            handleSetDefaultPersona(nextDefault);
          } else {
            setActivePersona(null);
            try {
              localStorage.removeItem(DEFAULT_PERSONA_STORAGE_KEY);
            } catch {}
          }
        }
      } else {
        const deletedCampId = deleteTarget.campaign.id;
        await api.deleteCampaign(deletedCampId);
        const [updatedCamps, updatedChars, updatedWorlds] = await Promise.all([
          api.listCampaigns(),
          api.listCharacters(),
          api.listWorlds(),
        ]);
        setCampaigns(updatedCamps);
        setCharacters(updatedChars);
        setWorlds(updatedWorlds);

        if (bundle?.campaign.id === deletedCampId) {
          campaignLoadSeqRef.current += 1;
          resetCampaignUiState();
          setBundle(null);
          setCampaignWorld(null);
          setCampaignCharacter(null);
          nav.replaceRoute({ kind: "home" });
        }
      }
      setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  const activeLeafTurn =
    bundle && bundle.active_branch_turns.length > 0
      ? bundle.active_branch_turns[bundle.active_branch_turns.length - 1]
      : null;
  const isLeafPhase5Pending = Boolean(activeLeafTurn?.telemetry?.phase5_pending);
  const isCampaignMutatingLocked =
    isStreaming || isPhase4Running || isLeafPhase5Pending;

  const handleAddCampaignCharacter = async (payload: AddCampaignCharacterPayload) => {
    if (!bundle) return;
    const updated = await api.addCampaignCharacter(bundle.campaign.id, payload);
    setBundle(updated);
    setCampaigns((prev) =>
      prev.map((c) => (c.id === updated.campaign.id ? updated.campaign : c))
    );
    setIsAddCharacterModalOpen(false);
  };

  const handleRemoveLeafAddedCharacter = async (characterId: string) => {
    if (!bundle || isCampaignMutatingLocked) return;
    try {
      const updated = await api.removeLeafAddedCharacter(
        bundle.campaign.id,
        characterId
      );
      setBundle(updated);
      setCampaigns((prev) =>
        prev.map((c) => (c.id === updated.campaign.id ? updated.campaign : c))
      );
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
    }
  };

  const campaignActiveCharacterIds = useMemo(() => {
    if (!bundle?.campaign) return new Set<string>();
    const activeIds = new Set<string>();
    const branchStateIds = Object.keys(bundle.character_states ?? {});
    const campaignCharIds =
      branchStateIds.length > 0
        ? branchStateIds
        : bundle.campaign.participant_character_ids?.length
          ? bundle.campaign.participant_character_ids
          : [bundle.campaign.character_id].filter(Boolean);

    // Collect all campaign character records (including historical/snapshots)
    const campaignRecords: CharacterRecord[] = [];
    for (const cid of campaignCharIds) {
      const rec =
        bundle.character_records?.[cid] ??
        (campaignCharacter?.id === cid ? campaignCharacter : null);
      if (rec) {
        campaignRecords.push(rec);
      }
    }

    for (const cid of campaignCharIds) {
      const cRec =
        campaignRecords.find((r) => r.id === cid) ??
        (campaignCharacter?.id === cid ? campaignCharacter : null);

      if (cRec?.name) {
        const matchingByName = characters.filter(
          (c) => c.name === cRec.name && !c.pending_deletion
        );
        if (matchingByName.length > 0) {
          // Sort by version descending, then created_at descending -> latest version first
          const latest = [...matchingByName].sort((a, b) => {
            const vDiff = (b.version ?? 1) - (a.version ?? 1);
            if (vDiff !== 0) return vDiff;
            return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
          })[0];
          activeIds.add(latest.id);
          continue;
        }
      }

      const directMatch = characters.find((c) => c.id === cid);
      if (directMatch) {
        activeIds.add(directMatch.id);
      }
    }

    return activeIds;
  }, [bundle?.campaign, bundle?.character_records, bundle?.character_states, characters, campaignCharacter]);

  const campaignParticipants = useMemo(
    () => characters.filter((ch) => campaignActiveCharacterIds.has(ch.id)),
    [characters, campaignActiveCharacterIds]
  );

  const liftedCodexCharacters = useMemo(
    () =>
      bundle && campaignCharacter
        ? buildCampaignCharacterEntries(
            bundle,
            campaignCharacter,
            campaignParticipants
          )
        : [],
    [bundle, campaignCharacter, campaignParticipants]
  );

  const effectiveActorModel = useMemo(
    () =>
      profileModels?.effective_actor_profile
        ? {
            providerId: profileModels.effective_actor_profile.provider_id,
            model: profileModels.effective_actor_profile.model,
            contextSize: profileModels.effective_actor_profile.context_size,
          }
        : appSettings?.actor_profile
          ? {
              providerId: appSettings.actor_profile.provider_id,
              model: appSettings.actor_profile.model,
              contextSize: appSettings.actor_profile.context_size,
            }
          : null,
    [profileModels?.effective_actor_profile, appSettings?.actor_profile]
  );

  const webgpuEditPermissions = useMemo(
    () =>
      computeWebGpuEditPermissions({
        role: currentUser?.role,
        singleUserMode,
        profileModels,
        appSettings,
      }),
    [currentUser?.role, singleUserMode, profileModels, appSettings]
  );

  const handleSwitchWebGpuModel = useCallback(
    async (nextModel: string, opts?: { targetContextSize?: number }) => {
      const perms = computeWebGpuEditPermissions({
        role: currentUser?.role,
        singleUserMode,
        profileModels,
        appSettings,
      });
      if (perms.branch === "user_profile" && profileModels) {
        const payload = buildWebGpuUserProfileSwitchPayload(
          profileModels,
          nextModel,
          opts?.targetContextSize
        );
        const updated = await api.updateProfileModels(payload);
        setProfileModels(updated);
        return;
      }
      if (perms.branch === "system_settings" && appSettings) {
        const nextSettings = buildWebGpuSystemSettingsSwitchPayload(
          appSettings,
          nextModel,
          opts?.targetContextSize
        );
        const res = await api.updateSettings(nextSettings);
        setAppSettings(res);
        const refreshed = await api.getProfileModels().catch(() => null);
        if (refreshed) {
          setProfileModels(refreshed);
        }
        return;
      }
      throw new Error("You do not have permission to change the active WebGPU model.");
    },
    [appSettings, currentUser?.role, profileModels, singleUserMode]
  );

  if (authChecking) {
    return (
      <div className="auth-stage-backdrop">
        <div style={{ color: "var(--text-secondary)", fontSize: "0.9rem" }}>
          Initializing CyberCantina...
        </div>
      </div>
    );
  }

  if (serverUnreachable !== null) {
    return (
      <>
        <ServerUnreachableScreen
          retrying={retryingConnection}
          detail={serverUnreachable}
          onRetry={() => {
            void bootstrapSession();
          }}
        />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  if (setupRequired) {
    return (
      <>
        <InitialSetupScreen onComplete={handleAuthenticated} />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  if (!currentUser) {
    return (
      <>
        <AuthScreen
          singleUserMode={singleUserMode}
          allowSelfRegistration={allowSelfRegistration}
          loginMessages={loginMessages}
          onAuthenticated={handleAuthenticated}
        />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  return (
    <ThemeProvider currentUser={currentUser}>
    <LocalRelayProvider
      currentUser={currentUser}
      effectiveActorModel={effectiveActorModel}
      canEditWebGpuModel={webgpuEditPermissions.canEditWebGpuModel}
      onSwitchWebGpuModel={handleSwitchWebGpuModel}
    >
    <div className={getShellClassNames(layout, Boolean(bundle))}>
      {bundle && layout.showBackdrop && (
        <div
          className="drawer-backdrop"
          onClick={layout.closeOverlays}
          aria-hidden="true"
        />
      )}
      {/* Left Sidebar: Campaign Context, Close Campaign & Campaign Tools */}
      <AppSidebar
        mode={layout.leftMode}
        onToggleCollapse={layout.toggleSidebar}
        onCloseOverlay={layout.closeOverlays}
        bundle={bundle}
        worldName={campaignWorld?.name}
        codexCount={
          bundle?.world_lore_nodes?.length ?? campaignWorld?.lore_nodes.length ?? 0
        }
        isCodexOpen={campaignWorldSheetTab === "codex"}
        onOpenCodex={() => {
          layout.closeOverlays();
          setCodexFocusRequest(null);
          setCampaignWorldSheetTab("codex");
        }}
        storyCount={
          storyMetrics.chapterCount > 0
            ? storyMetrics.chapterCount
            : storyMetrics.timelineCount > 1
              ? storyMetrics.timelineCount
              : 0
        }
        hasStoryAttention={storyMetrics.storyAttention}
        isStoryOpen={storyModalTab !== null}
        onOpenStory={() => {
          layout.closeOverlays();
          setStoryModalTab("chapters");
        }}
        partyCount={getActiveParties(bundle).length}
        isPartyOpen={isPartyModalOpen}
        onOpenParty={() => {
          layout.closeOverlays();
          setIsPartyModalOpen(true);
        }}
        onExportCampaign={
          bundle ? () => setExportingCampaign(bundle.campaign) : undefined
        }
        notes={notes}
        showNotesFlyout={showNotesFlyout}
        setShowNotesFlyout={setShowNotesFlyout}
        currentUser={currentUser}
        singleUserMode={singleUserMode}
        setNotesModalInitialId={setNotesModalInitialId}
        setShowNotesModal={setShowNotesModal}
        setProfileInitialTab={setProfileInitialTab}
        setShowProfileModal={setShowProfileModal}
        setAdminInitialTab={setAdminInitialTab}
        setShowAdminModal={setShowAdminModal}
        handleCloseCampaign={handleCloseCampaign}
        handleLogout={handleLogout}
      />

      {/* Quick Player Notes Flyout Drawer */}
      {showNotesFlyout && (
        <NotesFlyout
          isOpen={showNotesFlyout}
          notes={notes}
          contextTags={noteContextTags}
          activeCampaignName={bundle?.campaign?.name}
          activeWorldName={(campaignWorld || activeWorld)?.name}
          activeCharacterName={(campaignCharacter || activeCharacter)?.name}
          onClose={() => setShowNotesFlyout(false)}
          onOpenModal={(noteId) => {
            setNotesModalInitialId(noteId);
            setShowNotesModal(true);
          }}
          onToggleStar={handleToggleNoteStar}
          onQuickAdd={handleQuickAddNote}
          onDeleteNote={handleDeleteNote}
        />
      )}

      {/* Center Roleplay Stage or Central Home Screen */}
      {bundle && campaignCharacter ? (
        <ChatStage
          bundle={bundle}
          world={campaignWorld}
          character={campaignCharacter}
          pendingLocationOverrideId={pendingLocationOverrideId}
          isStreaming={isStreaming}
          isPhase4Running={isPhase4Running}
          phase3Progress={phase3Progress}
          phase4ProgressByTurn={phase4ProgressByTurn}
          liveStream={liveStream}
          streamError={streamError}
          onDismissStreamError={dismissStreamError}
          onStopTurn={stopTurnStream}
          onOpenSettings={handleOpenModelSettings}
          onRetryPhase5={handleRetryPhase5}
          onSendTurn={handleSendTurn}
          onCheckoutTurn={handleCheckoutTurn}
          onDeleteLastTurn={handleDeleteLastTurn}
          scrollTargetTurn={scrollTargetTurn}
          focusComposerNonce={focusComposerNonce}
          onOpenStoryTimelines={() => {
            layout.closeOverlays();
            setStoryModalTab("timelines");
          }}
          showSidebarToggle={layout.showMobileMenuButton}
          isSidebarOpen={layout.isSidebarOpen}
          onToggleSidebar={layout.toggleSidebar}
          isInspectorOpen={layout.isInspectorOpen}
          onToggleInspector={layout.toggleInspector}
          hasInspectorAttention={Boolean(pendingLocationOverrideId)}
          isMobileLayout={layout.tier === "mobile"}
          onUpdateTurnBookmark={handleUpdateTurnBookmark}
          onSummarizeTurnForBookmark={handleSummarizeTurnForBookmark}
          onCampaignBundleChange={setBundle}
          onOpenCodex={() => {
            layout.closeOverlays();
            setCodexFocusRequest(null);
            setCampaignWorldSheetTab("codex");
          }}
          onOpenPartyModal={() => {
            layout.closeOverlays();
            setIsPartyModalOpen(true);
          }}
          onOpenMechanicsHelp={handleOpenMechanicsGuide}
          onOpenChapterInStory={(chapterId) => {
            layout.closeOverlays();
            setStoryInitialChapterId(chapterId);
            setStoryModalTab("chapters");
          }}
          onRequestCloseChapter={(turn) => {
            setChapterCreateTargetTurnId(turn.id);
          }}
          contextHealthRequest={contextHealthRequest}
          memoryConfig={appSettings?.memory_config}
          routingConfig={profileModels?.effective_model_routing ?? null}
          onUpdateCampaignRoutingMode={handleUpdateCampaignRoutingMode}
        />
      ) : (
        <HomeScreen
          personas={personas}
          characters={characters}
          worlds={worlds}
          campaigns={campaigns}
          activePersona={activePersona}
          currentUser={currentUser}
          singleUserMode={singleUserMode}
          homeMessages={homeMessages}
          routeNotice={routeNotice}
          onDismissRouteNotice={() => setRouteNotice(null)}
          notesCount={notes.length}
          onSelectCampaign={(c) => {
            setRouteNotice(null);
            nav.navigateTo({ kind: "campaign", campaignId: c.id });
          }}
          onInspectCharacter={(c) => setInspectingCharacter(c)}
          onInspectWorld={(w) => setInspectingWorld(w)}
          onEditPersona={(p) => {
            setEditingPersona(p);
            setShowPersonaModal(true);
          }}
          onSetActivePersona={(p) => handleSetDefaultPersona(p)}
          onNewCampaign={() => {
            if (worlds.length > 0 && characters.length > 0) {
              setShowNewCampaignModal(true);
            } else if (worlds.length === 0) {
              setShowWorldWizard(true);
            } else {
              setShowCharWizard(true);
            }
          }}
          onNewCharacter={() => setShowCharWizard(true)}
          onNewWorld={() => setShowWorldWizard(true)}
          onNewPersona={() => {
            setEditingPersona(null);
            setShowPersonaModal(true);
          }}
          onOpenProfile={() => {
            setProfileInitialTab("preferences");
            setProfileInitialSubTab(undefined);
            setProfileInitialOpenWizard(false);
            setShowProfileModal(true);
          }}
          onOpenAdmin={() => {
            setAdminInitialTab("users");
            setAdminInitialOpenWizard(false);
            setShowAdminModal(true);
          }}
          onOpenProviders={() => {
            if (currentUser?.role === "admin") {
              setAdminInitialTab("providers");
              setAdminInitialOpenWizard(false);
              setShowAdminModal(true);
            } else {
              setProfileInitialTab("preferences");
              setProfileInitialSubTab("providers");
              setProfileInitialOpenWizard(false);
              setShowProfileModal(true);
            }
          }}
          onOpenGuidedSetup={() => {
            if (currentUser?.role === "admin") {
              setAdminInitialTab("providers");
              setAdminInitialOpenWizard(true);
              setShowAdminModal(true);
            } else {
              setProfileInitialTab("preferences");
              setProfileInitialSubTab("providers");
              setProfileInitialOpenWizard(true);
              setShowProfileModal(true);
            }
          }}
          effectiveActorModel={effectiveActorModel}
          allowUserProviders={Boolean(
            profileModels?.allow_user_providers ?? appSettings?.allow_user_providers
          )}
          onOpenNotes={() => {
            setNotesModalInitialId(undefined);
            setShowNotesModal(true);
          }}
          canInstallApp={pwa.canInstall}
          onInstallApp={pwa.promptInstall}
          onLogout={handleLogout}
          onExportCampaign={(camp) => setExportingCampaign(camp)}
          onDeleteCampaign={(camp) => handleRequestDeleteCampaign(undefined, camp)}
          onDeleteCharacter={(char) => handleRequestDeleteCharacter(undefined, char)}
          onDeleteWorld={(w) => handleRequestDeleteWorld(undefined, w)}
          onUpdateCharacter={(char) => {
            setSeedUpdateError(null);
            setSeedUpdateTarget({ kind: "character", character: char });
          }}
          onUpdateWorld={(w) => {
            setSeedUpdateError(null);
            setSeedUpdateTarget({ kind: "world", world: w });
          }}
          onDeletePersona={(p) => handleRequestDeletePersona(undefined, p)}
          onRefreshData={async () => {
            const [c, w, p, camp] = await Promise.all([
              api.listCharacters(),
              api.listWorlds(),
              api.listPersonas(),
              api.listCampaigns(),
            ]);
            setCharacters(c);
            setWorlds(w);
            setPersonas(p);
            setCampaigns(camp);
          }}
          onOpenCharacterWizardWithDraft={(draft, autoWorld, preassignedId, mediaWarning) => {
            setWizardInitialDraft(draft);
            setWizardInitialWorldDraft(autoWorld);
            setWizardInitialPreassignedId(preassignedId || null);
            setWizardInitialMediaWarning(mediaWarning ?? null);
            setShowCharWizard(true);
          }}
        />
      )}

      {/* Right Live World & Mind Inspector (rendered only when campaign is open) */}
      {bundle && campaignWorld && campaignCharacter && (
        <LiveInspector
          mode={layout.rightMode}
          onClose={layout.toggleInspector}
          bundle={bundle}
          world={campaignWorld}
          character={campaignCharacter}
          participants={campaignParticipants}
          pendingLocationOverrideId={pendingLocationOverrideId}
          onOverrideLocation={handleOverrideLocation}
          onOverridePlayerPhysicalState={handleOverridePlayerPhysicalState}
          onOpenWorldSheet={() => {
            setCodexFocusRequest(null);
            setCampaignWorldSheetTab("base");
          }}
          onOpenCharacterInCodex={(characterId) => {
            layout.closeOverlays();
            setCodexFocusRequest({
              kind: "character",
              characterId,
              initialSubtab: "current",
              nonce: ++codexFocusNonceRef.current,
            });
            setCampaignWorldSheetTab("codex");
          }}
          onOpenPersonaInCodex={(personaId) => {
            layout.closeOverlays();
            setCodexFocusRequest({
              kind: "persona",
              personaId,
              nonce: ++codexFocusNonceRef.current,
            });
            setCampaignWorldSheetTab("codex");
          }}
          onSaveCampaignMap={handleSaveCampaignMap}
          onSaveCampaignLocationLore={handleSaveCampaignLocationLore}
          onSaveCampaignContainerLore={handleSaveCampaignContainerLore}
          onToggleCampaignLoreReveal={handleToggleCampaignLoreReveal}
          onToggleCampaignEdgeReveal={handleToggleCampaignEdgeReveal}
          onSaveCampaignLocationProps={handleSaveCampaignLocationProps}
          onToggleCampaignPropReveal={handleToggleCampaignPropReveal}
          onTransferCampaignProp={handleTransferCampaignProp}
          onOpenAddCharacterModal={() => setIsAddCharacterModalOpen(true)}
          onRemoveLeafAddedCharacter={handleRemoveLeafAddedCharacter}
          onOpenMechanicsHelp={handleOpenMechanicsGuide}
          isMutatingLocked={isCampaignMutatingLocked}
        />
      )}

      {/* Lifted Campaign Story & Branch Graph Modal */}
      {bundle && storyModalTab !== null && (
        <StoryModal
          isOpen={storyModalTab !== null}
          initialTab={storyModalTab}
          initialChapterId={storyInitialChapterId}
          pendingChapterStream={pendingChapterStream}
          onClearPendingChapterStream={() => setPendingChapterStream(null)}
          onCampaignBundleChange={setBundle}
          routingConfig={profileModels?.effective_model_routing ?? null}
          onOpenNewChapterModal={() => {
            setChapterCreateTargetTurnId("");
          }}
          onClose={() => {
            setStoryModalTab(null);
            setStoryInitialChapterId(null);
          }}
          bundle={bundle}
          isMutatingLocked={isStreaming || isPhase4Running}
          onZoomToTurn={handleZoomToStoryTurn}
          onSwitchTimeline={handleSwitchStoryTimeline}
          onBranchFromTurn={handleBranchFromStoryTurn}
          onUpdateMajorEvent={handleUpdateCampaignMajorEvent}
          onDeleteMajorEvent={handleDeleteCampaignMajorEvent}
          onOpenMechanicsHelp={handleOpenMechanicsGuide}
          onOpenEpisodicMemory={() => {
            setStoryModalTab(null);
            setStoryInitialChapterId(null);
            setContextHealthRequest({
              tab: "episodic_memory",
              nonce: Date.now(),
            });
          }}
        />
      )}

      {bundle && chapterCreateTargetTurnId !== null && (
        <ChapterCreateModal
          isOpen={chapterCreateTargetTurnId !== null}
          campaignId={bundle.campaign.id}
          turns={bundle.active_branch_turns}
          chapters={bundle.chapters ?? []}
          initialEndTurnId={chapterCreateTargetTurnId || null}
          isBusy={isStreaming || isPhase4Running}
          routingConfig={profileModels?.effective_model_routing ?? null}
          onClose={() => setChapterCreateTargetTurnId(null)}
          onCreatedManual={(updatedBundle) => {
            setBundle(updatedBundle);
            setChapterCreateTargetTurnId(null);
          }}
          onCreateAndStream={({
            bundle: updatedBundle,
            chapterId,
            povMode,
            lengthPreset,
            steeringNote,
            keepExistingTitle,
            routingMode,
            routingRuleId,
          }) => {
            setBundle(updatedBundle);
            setChapterCreateTargetTurnId(null);
            setStoryInitialChapterId(chapterId);
            setPendingChapterStream({
              chapterId,
              povMode,
              lengthPreset,
              steeringNote,
              keepExistingTitle,
              overwriteUserEdits: true,
              routingMode,
              routingRuleId,
            });
            setStoryModalTab("chapters");
          }}
        />
      )}

      {/* Running Campaign Export Modal */}
      {exportingCampaign && (
        <ExportCampaignModal
          campaign={exportingCampaign}
          onClose={() => setExportingCampaign(null)}
        />
      )}

      {/* Lifted Campaign World Sheet / Codex Modal (rendered outside inspector container) */}
      {bundle && campaignWorld && campaignCharacter && campaignWorldSheetTab !== null && (
        <WorldInspectorModal
          key={`${bundle.campaign.id}:${campaignWorldSheetTab}`}
          world={{
            ...campaignWorld,
            containers: bundle.containers ?? campaignWorld.containers ?? [],
            locations: bundle.visible_locations,
            edges: bundle.visible_edges ?? campaignWorld.edges,
            lore_nodes: bundle.world_lore_nodes ?? campaignWorld.lore_nodes,
          }}
          mode="campaign"
          initialTab={campaignWorldSheetTab}
          initialCodexFocus={codexFocusRequest}
          campaignId={bundle.campaign.id}
          activePersona={bundle.campaign.persona_snapshot ?? null}
          activePersonaTurnState={bundle.current_persona_turn_state ?? null}
          campaignCharacters={liftedCodexCharacters}
          activeBranchTurns={bundle.active_branch_turns}
          activeLocationId={bundle.active_location.id}
          visitedContainerIds={
            bundle.current_world_snapshot.visited_container_ids ?? []
          }
          revealedLoreIds={bundle.current_world_snapshot.revealed_lore_ids ?? []}
          revealedEdgeIds={bundle.current_world_snapshot.revealed_edge_ids ?? []}
          revealedPropIds={bundle.current_world_snapshot.revealed_prop_ids ?? []}
          parties={getActiveParties(bundle)}
          characterStates={bundle.character_states ?? {}}
          characterRecords={{
            ...Object.fromEntries(campaignParticipants.map((p) => [p.id, p])),
            ...(bundle.character_records ?? {}),
          }}
          worldTimestamp={bundle.current_world_snapshot.world_timestamp}
          campaignWorldSettings={bundle.campaign.world_settings}
          appSettings={appSettings}
          isAdmin={currentUser.role === "admin"}
          isMutatingLocked={isCampaignMutatingLocked}
          onSaveCampaignWorldSettings={handleUpdateCampaignWorldSettings}
          onSaveCampaignWorldLore={handleSaveCampaignWorldLore}
          onSaveCampaignLocationLore={handleSaveCampaignLocationLore}
          onSaveCampaignContainerLore={handleSaveCampaignContainerLore}
          onToggleCampaignLoreReveal={handleToggleCampaignLoreReveal}
          onToggleCampaignEdgeReveal={handleToggleCampaignEdgeReveal}
          onSaveCampaignLocationProps={handleSaveCampaignLocationProps}
          onToggleCampaignPropReveal={handleToggleCampaignPropReveal}
          onTransferCampaignProp={handleTransferCampaignProp}
          onSaveCampaignMap={handleSaveCampaignMap}
          onToggleItemEquip={handleToggleItemEquip}
          onUpdateCampaignMemories={handleUpdateCampaignMemories}
          onOverrideCharacterLocation={handleOverrideCharacterLocation}
          onOverrideCharacterPhysicalState={handleOverrideCharacterPhysicalState}
          onOverrideCharacterObjective={handleOverrideCharacterObjective}
          onOverridePlayerPhysicalState={handleOverridePlayerPhysicalState}
          campaignPrimaryCharacterId={bundle.campaign.character_id}
          leafTurn={activeLeafTurn}
          onOpenAddCharacterModal={() => setIsAddCharacterModalOpen(true)}
          onRemoveLeafAddedCharacter={handleRemoveLeafAddedCharacter}
          onClose={() => {
            setCampaignWorldSheetTab(null);
            setCodexFocusRequest(null);
          }}
          onSaved={(_updatedWorld, closeModal = true) => {
            if (closeModal) {
              setCampaignWorldSheetTab(null);
              setCodexFocusRequest(null);
            }
          }}
        />
      )}

      {/* Lifted Mid-Campaign Add Character Modal */}
      {bundle && campaignWorld && isAddCharacterModalOpen && (
        <AddCampaignCharacterModal
          isOpen={isAddCharacterModalOpen}
          onClose={() => setIsAddCharacterModalOpen(false)}
          bundle={bundle}
          allCharacters={characters}
          worlds={worlds}
          branchTurns={bundle.active_branch_turns}
          isMutatingLocked={isCampaignMutatingLocked}
          onSubmit={handleAddCampaignCharacter}
          onSuggestMovementPlan={(payload) =>
            api.suggestCampaignMovementPlan(bundle.campaign.id, payload)
          }
        />
      )}

      {/* Lifted Party Management Modal */}
      {bundle && campaignWorld && isPartyModalOpen && (() => {
        const activeParties = getActiveParties(bundle);
        const charRecordMap: Record<string, CharacterRecord> = {
          ...(bundle.character_records ?? {}),
        };
        for (const p of campaignParticipants) {
          if (p.id && !charRecordMap[p.id]) {
            charRecordMap[p.id] = p;
          }
        }
        const nameMap: Record<string, string> = Object.fromEntries(
          Object.values(charRecordMap).map((c) => [c.id, c.name])
        );
        return (
          <PartyManagementModal
            isOpen={isPartyModalOpen}
            onClose={() => setIsPartyModalOpen(false)}
            campaignId={bundle.campaign.id}
            parties={activeParties}
            activeLocationId={bundle.active_location.id}
            locations={bundle.visible_locations}
            edges={bundle.visible_edges}
            revealedEdgeIds={bundle.current_world_snapshot.revealed_edge_ids ?? EMPTY_STRING_ARRAY}
            visitedLocationIds={bundle.current_world_snapshot.visited_location_ids ?? EMPTY_STRING_ARRAY}
            unlockLore={bundle.campaign.world_settings?.unlock_lore ?? false}
            presentCharacterIds={bundle.present_character_ids ?? []}
            characterRecords={charRecordMap}
            characterStates={bundle.character_states ?? {}}
            worldTimestamp={bundle.current_world_snapshot.world_timestamp}
            personaName={bundle.campaign.persona_snapshot?.name ?? null}
            isMutatingLocked={isStreaming || isPhase4Running}
            onSubmitPartyTurn={(action) => {
              void handleSendTurn({
                userMessage: formatPartyActionTurnMessage(action, nameMap),
                diceMode: "auto",
                partyAction: action,
              });
            }}
            onOverrideCharacterLocation={handleOverrideCharacterLocation}
            onCreateNpcParty={handleCreateNpcParty}
            onDisbandNpcParty={handleDisbandParty}
            onPatchPartyMovementPlan={handlePatchPartyMovementPlan}
            onPatchCharacterMovementPlan={handlePatchCharacterMovementPlan}
            onSuggestMovementPlan={(payload) =>
              api.suggestCampaignMovementPlan(bundle.campaign.id, payload)
            }
            onOpenMechanicsHelp={handleOpenMechanicsGuide}
          />
        );
      })()}

      {/* Modals */}
      <AppModals
        DEFAULT_PERSONA_STORAGE_KEY={DEFAULT_PERSONA_STORAGE_KEY}
        currentUser={currentUser}
        setCurrentUser={setCurrentUser}
        singleUserMode={singleUserMode}
        worlds={worlds}
        setWorlds={setWorlds}
        characters={characters}
        setCharacters={setCharacters}
        personas={personas}
        setPersonas={setPersonas}
        setCampaigns={setCampaigns}
        notes={notes}
        bundle={bundle}
        activeWorld={activeWorld}
        setActiveWorld={setActiveWorld}
        activeCharacter={activeCharacter}
        setActiveCharacter={setActiveCharacter}
        activePersona={activePersona}
        setActivePersona={setActivePersona}
        campaignWorld={campaignWorld}
        setCampaignWorld={setCampaignWorld}
        campaignCharacter={campaignCharacter}
        setCampaignCharacter={setCampaignCharacter}
        inspectingCharacter={inspectingCharacter}
        setInspectingCharacter={setInspectingCharacter}
        inspectingWorld={inspectingWorld}
        setInspectingWorld={setInspectingWorld}
        noteContextTags={noteContextTags}
        deleteTarget={deleteTarget}
        setDeleteTarget={setDeleteTarget}
        isDeleting={isDeleting}
        handleConfirmDelete={handleConfirmDelete}
        showCharWizard={showCharWizard}
        setShowCharWizard={setShowCharWizard}
        wizardInitialDraft={wizardInitialDraft}
        setWizardInitialDraft={setWizardInitialDraft}
        wizardInitialPreassignedId={wizardInitialPreassignedId}
        setWizardInitialPreassignedId={setWizardInitialPreassignedId}
        wizardInitialWorldDraft={wizardInitialWorldDraft}
        setWizardInitialWorldDraft={setWizardInitialWorldDraft}
        wizardInitialMediaWarning={wizardInitialMediaWarning}
        setWizardInitialMediaWarning={setWizardInitialMediaWarning}
        showWorldWizard={showWorldWizard}
        setShowWorldWizard={setShowWorldWizard}
        showProfileModal={showProfileModal}
        setShowProfileModal={setShowProfileModal}
        profileInitialTab={profileInitialTab}
        profileInitialSubTab={profileInitialSubTab}
        setProfileInitialSubTab={setProfileInitialSubTab}
        profileInitialOpenWizard={profileInitialOpenWizard}
        setProfileInitialOpenWizard={setProfileInitialOpenWizard}
        setProfileModels={setProfileModels}
        showAdminModal={showAdminModal}
        setShowAdminModal={setShowAdminModal}
        adminInitialTab={adminInitialTab}
        setAdminInitialTab={setAdminInitialTab}
        adminInitialOpenWizard={adminInitialOpenWizard}
        setAdminInitialOpenWizard={setAdminInitialOpenWizard}
        inactiveUserPurgeDays={inactiveUserPurgeDays}
        appSettings={appSettings}
        setAppSettings={setAppSettings}
        onMessagesUpdated={async () => {
          await Promise.all([refreshAuthStatus(), refreshHomeMessages()]);
        }}
        showNotesModal={showNotesModal}
        setShowNotesModal={setShowNotesModal}
        notesModalInitialId={notesModalInitialId}
        setNotesModalInitialId={setNotesModalInitialId}
        showPersonaModal={showPersonaModal}
        setShowPersonaModal={setShowPersonaModal}
        editingPersona={editingPersona}
        setEditingPersona={setEditingPersona}
        showNewCampaignModal={showNewCampaignModal}
        setShowNewCampaignModal={setShowNewCampaignModal}
        handleSaveNote={handleSaveNote}
        handleDeleteNote={handleDeleteNote}
        handleToggleNoteStar={handleToggleNoteStar}
        handleSetDefaultPersona={handleSetDefaultPersona}
        onLaunchCampaign={launchCreatedCampaign}
        handleAccountDeleted={handleAccountDeleted}
        refreshAuthStatus={refreshAuthStatus}
        loadWorkspaceData={loadWorkspaceData}
        seedUpdateTarget={seedUpdateTarget}
        setSeedUpdateTarget={setSeedUpdateTarget}
        seedUpdateBusy={seedUpdateBusy}
        seedUpdateError={seedUpdateError}
        seedUpdateRevision={seedUpdateRevision}
        onConfirmSeedUpdate={handleConfirmSeedUpdate}
        onDismissSeedUpdate={handleDismissSeedUpdate}
      />

      <NavigationGuardModal
        prompt={nav.guardPrompt}
        onConfirm={nav.confirmGuard}
        onCancel={nav.cancelGuard}
      />

      <PwaUpdateBanner
        visible={pwa.needRefresh}
        isStreaming={isStreaming}
        isUpdating={pwa.isUpdating}
        onReload={pwa.applyUpdate}
        onDismiss={pwa.dismissUpdate}
      />
    </div>
    </LocalRelayProvider>
    </ThemeProvider>
  );
};

export const App: React.FC = () => (
  <NavigationHistoryProvider>
    <AppShell />
  </NavigationHistoryProvider>
);
