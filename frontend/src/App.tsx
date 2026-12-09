import React, { useCallback, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { AppSidebar } from "./components/AppSidebar";
import { AuthScreen, InitialSetupScreen } from "./components/AuthModals";
import { CampaignModalsHost } from "./components/CampaignModalsHost";
import { ChatStage } from "./components/ChatStage";
import { HomeScreen } from "./components/HomeScreen";
import { LiveInspector } from "./components/LiveInspector";
import { NotesFlyout } from "./components/NotesDrawer";
import { PwaUpdateBanner } from "./components/shared/PwaUpdateBanner";
import { ServerUnreachableScreen } from "./components/shared/ServerUnreachableScreen";
import {
  WorkspaceGmDrawer,
  WorkspaceGmTriggerButton,
} from "./components/workspaceGm";
import { countVisibleTimelines } from "./components/story/branchGraphLayout";
import { useAppAuthAndBootstrap } from "./hooks/useAppAuthAndBootstrap";
import { useCampaignShellModals } from "./hooks/useCampaignShellModals";
import { useCampaignTurnActions } from "./hooks/useCampaignTurnActions";
import { usePwaLifecycle } from "./hooks/usePwaLifecycle";
import { useResponsiveCampaignLayout } from "./hooks/useResponsiveCampaignLayout";
import { useVisualViewport } from "./hooks/useVisualViewport";
import { useWorkspaceCatalogAndNotes } from "./hooks/useWorkspaceCatalogAndNotes";
import { useWorkspaceGm } from "./hooks/useWorkspaceGm";
import { LocalRelayProvider } from "./providers/LocalRelayContext";
import {
  NavigationHistoryProvider,
  useNavigationHistory,
} from "./providers/NavigationHistoryContext";
import { ThemeProvider } from "./providers/ThemeContext";
import type {
  CampaignStateBundle,
  CharacterRecord,
  UserProfile,
  WorldRecord,
} from "./types";
import {
  computeCampaignActiveCharacterIds,
} from "./utils/appShellHelpers";
import { getShellClassNames } from "./utils/campaignLayout";
import { getActiveParties } from "./utils/partyHelpers";

const AppShell: React.FC = () => {
  useVisualViewport();
  const nav = useNavigationHistory();
  const pwa = usePwaLifecycle();
  const campaignLoadSeqRef = useRef(0);

  const [bundle, setBundle] = useState<CampaignStateBundle | null>(null);
  const [campaignWorld, setCampaignWorld] = useState<WorldRecord | null>(null);
  const [campaignCharacter, setCampaignCharacter] =
    useState<CharacterRecord | null>(null);
  const [showNotesFlyout, setShowNotesFlyout] = useState(false);

  const handlePanelOpened = useCallback(() => {
    setShowNotesFlyout(false);
  }, []);

  const layout = useResponsiveCampaignLayout({
    hasCampaign: Boolean(bundle),
    hasTopPopoverOpen: showNotesFlyout,
    onPanelOpened: handlePanelOpened,
  });

  const turnActions = useCampaignTurnActions({
    bundle,
    setBundle,
    setCampaignWorld,
  });

  const activeLeafTurn =
    bundle && bundle.active_branch_turns.length > 0
      ? bundle.active_branch_turns[bundle.active_branch_turns.length - 1]
      : null;
  const isLeafPhase5Pending = Boolean(activeLeafTurn?.telemetry?.phase5_pending);
  const isCampaignMutatingLocked =
    turnActions.isStreaming ||
    turnActions.isPhase4Running ||
    isLeafPhase5Pending;

  const shellModals = useCampaignShellModals({
    bundle,
    campaignWorld,
    isStreaming: turnActions.isStreaming,
    setPendingLocationOverrideId: turnActions.setPendingLocationOverrideId,
    handleCheckoutTurn: turnActions.handleCheckoutTurn,
    showNotesFlyout,
    setShowNotesFlyout,
    layout,
    nav,
  });

  const catalog = useWorkspaceCatalogAndNotes({
    bundle,
    setBundle,
    campaignWorld,
    setCampaignWorld,
    campaignCharacter,
    setCampaignCharacter,
    campaignLoadSeqRef,
    resetCampaignUiState: shellModals.resetCampaignUiState,
    setIsAddCharacterModalOpen: shellModals.setIsAddCharacterModalOpen,
    isStreaming: turnActions.isStreaming,
    isCampaignMutatingLocked,
    setStreamError: turnActions.setStreamError,
    nav,
  });

  const auth = useAppAuthAndBootstrap({
    bundle,
    setBundle,
    setCampaignWorld,
    setCampaignCharacter,
    campaignLoadSeqRef,
    resetCampaignUiState: shellModals.resetCampaignUiState,
    nav,
    worlds: catalog.worlds,
    characters: catalog.characters,
    setCampaigns: catalog.setCampaigns,
    setWorlds: catalog.setWorlds,
    setCharacters: catalog.setCharacters,
    setPersonas: catalog.setPersonas,
    setActiveWorld: catalog.setActiveWorld,
    setActiveCharacter: catalog.setActiveCharacter,
    setActivePersona: catalog.setActivePersona,
    setNotes: catalog.setNotes,
  });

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

  const campaignActiveCharacterIds = useMemo(
    () =>
      computeCampaignActiveCharacterIds(
        bundle,
        catalog.characters,
        campaignCharacter
      ),
    [bundle, catalog.characters, campaignCharacter]
  );

  const campaignParticipants = useMemo(
    () =>
      catalog.characters.filter((ch) => campaignActiveCharacterIds.has(ch.id)),
    [catalog.characters, campaignActiveCharacterIds]
  );

  if (auth.authChecking) {
    return (
      <div className="auth-stage-backdrop">
        <div style={{ color: "var(--text-secondary)", fontSize: "0.9rem" }}>
          Initializing CyberCantina...
        </div>
      </div>
    );
  }

  if (auth.serverUnreachable !== null) {
    return (
      <>
        <ServerUnreachableScreen
          retrying={auth.retryingConnection}
          detail={auth.serverUnreachable}
          onRetry={() => {
            void auth.bootstrapSession();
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

  if (auth.setupRequired) {
    return (
      <>
        <InitialSetupScreen onComplete={auth.handleAuthenticated} />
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

  if (!auth.currentUser) {
    return (
      <>
        <AuthScreen
          singleUserMode={auth.singleUserMode}
          allowSelfRegistration={auth.allowSelfRegistration}
          loginMessages={auth.loginMessages}
          onAuthenticated={auth.handleAuthenticated}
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
    <ThemeProvider currentUser={auth.currentUser}>
      <LocalRelayProvider
        currentUser={auth.currentUser}
        effectiveActorModel={auth.effectiveActorModel}
        canEditWebGpuModel={auth.webgpuEditPermissions.canEditWebGpuModel}
        onSwitchWebGpuModel={auth.handleSwitchWebGpuModel}
      >
        <AppAuthenticatedWorkspace
          currentUser={auth.currentUser}
          bundle={bundle}
          setBundle={setBundle}
          campaignWorld={campaignWorld}
          setCampaignWorld={setCampaignWorld}
          campaignCharacter={campaignCharacter}
          setCampaignCharacter={setCampaignCharacter}
          campaignParticipants={campaignParticipants}
          activeLeafTurn={activeLeafTurn}
          isCampaignMutatingLocked={isCampaignMutatingLocked}
          catalog={catalog}
          auth={auth}
          layout={layout}
          shellModals={shellModals}
          turnActions={turnActions}
          nav={nav}
          pwa={pwa}
          storyMetrics={storyMetrics}
          showNotesFlyout={showNotesFlyout}
          setShowNotesFlyout={setShowNotesFlyout}
        />
      </LocalRelayProvider>
    </ThemeProvider>
  );
};

interface AppAuthenticatedWorkspaceProps {
  currentUser: UserProfile;
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  campaignWorld: WorldRecord | null;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  campaignCharacter: CharacterRecord | null;
  setCampaignCharacter: React.Dispatch<
    React.SetStateAction<CharacterRecord | null>
  >;
  campaignParticipants: CharacterRecord[];
  activeLeafTurn: CampaignStateBundle["active_branch_turns"][number] | null;
  isCampaignMutatingLocked: boolean;
  catalog: ReturnType<typeof useWorkspaceCatalogAndNotes>;
  auth: ReturnType<typeof useAppAuthAndBootstrap>;
  layout: ReturnType<typeof useResponsiveCampaignLayout>;
  shellModals: ReturnType<typeof useCampaignShellModals>;
  turnActions: ReturnType<typeof useCampaignTurnActions>;
  nav: ReturnType<typeof useNavigationHistory>;
  pwa: ReturnType<typeof usePwaLifecycle>;
  storyMetrics: {
    timelineCount: number;
    chapterCount: number;
    storyAttention: boolean;
  };
  showNotesFlyout: boolean;
  setShowNotesFlyout: React.Dispatch<React.SetStateAction<boolean>>;
}

function AppAuthenticatedWorkspace({
  currentUser,
  bundle,
  setBundle,
  campaignWorld,
  setCampaignWorld,
  campaignCharacter,
  setCampaignCharacter,
  campaignParticipants,
  activeLeafTurn,
  isCampaignMutatingLocked,
  catalog,
  auth,
  layout,
  shellModals,
  turnActions,
  nav,
  pwa,
  storyMetrics,
  showNotesFlyout,
  setShowNotesFlyout,
}: AppAuthenticatedWorkspaceProps) {
  const allowUserProviders = Boolean(
    auth.profileModels?.allow_user_providers ??
      auth.appSettings?.allow_user_providers
  );
  const handleOpenProviders = useCallback(() => {
    if (currentUser.role === "admin") {
      auth.setAdminInitialTab("providers");
      auth.setAdminInitialOpenWizard(false);
      auth.setShowAdminModal(true);
    } else {
      auth.setProfileInitialTab("preferences");
      auth.setProfileInitialSubTab("providers");
      auth.setProfileInitialOpenWizard(false);
      auth.setShowProfileModal(true);
    }
  }, [auth, currentUser.role]);
  const handleOpenGuidedSetup = useCallback(() => {
    if (currentUser.role === "admin") {
      auth.setAdminInitialTab("providers");
      auth.setAdminInitialOpenWizard(true);
      auth.setShowAdminModal(true);
    } else {
      auth.setProfileInitialTab("preferences");
      auth.setProfileInitialSubTab("providers");
      auth.setProfileInitialOpenWizard(true);
      auth.setShowProfileModal(true);
    }
  }, [auth, currentUser.role]);

  const workspaceGm = useWorkspaceGm({
    currentUser,
    profileModels: auth.profileModels,
    appSettings: auth.appSettings,
    allowUserProviders,
  });

  return (
        <div
          className={getShellClassNames(
            layout,
            Boolean(bundle),
            workspaceGm.isOpen
          )}
        >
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
              bundle?.world_lore_nodes?.length ??
              campaignWorld?.lore_nodes.length ??
              0
            }
            isCodexOpen={shellModals.campaignWorldSheetTab === "codex"}
            onOpenCodex={() => {
              layout.closeOverlays();
              shellModals.setCodexFocusRequest(null);
              shellModals.setCampaignWorldSheetTab("codex");
            }}
            storyCount={
              storyMetrics.chapterCount > 0
                ? storyMetrics.chapterCount
                : storyMetrics.timelineCount > 1
                  ? storyMetrics.timelineCount
                  : 0
            }
            hasStoryAttention={storyMetrics.storyAttention}
            isStoryOpen={shellModals.storyModalTab !== null}
            onOpenStory={() => {
              layout.closeOverlays();
              shellModals.setStoryModalTab("chapters");
            }}
            partyCount={getActiveParties(bundle).length}
            isPartyOpen={shellModals.isPartyModalOpen}
            onOpenParty={() => {
              layout.closeOverlays();
              shellModals.setIsPartyModalOpen(true);
            }}
            onSaveWorldToLibrary={
              bundle ? () => shellModals.setIsSaveWorldModalOpen(true) : undefined
            }
            isSaveWorldDisabled={isCampaignMutatingLocked}
            onExportCampaign={
              bundle ? () => shellModals.setExportingCampaign(bundle.campaign) : undefined
            }
            notes={catalog.notes}
            showNotesFlyout={showNotesFlyout}
            setShowNotesFlyout={setShowNotesFlyout}
            currentUser={currentUser}
            singleUserMode={auth.singleUserMode}
            setNotesModalInitialId={catalog.setNotesModalInitialId}
            setShowNotesModal={catalog.setShowNotesModal}
            setProfileInitialTab={auth.setProfileInitialTab}
            setShowProfileModal={auth.setShowProfileModal}
            setAdminInitialTab={auth.setAdminInitialTab}
            setShowAdminModal={auth.setShowAdminModal}
            handleCloseCampaign={auth.handleCloseCampaign}
            handleLogout={auth.handleLogout}
          />

          {/* Quick Player Notes Flyout Drawer */}
          {showNotesFlyout && (
            <NotesFlyout
              isOpen={showNotesFlyout}
              notes={catalog.notes}
              contextTags={catalog.noteContextTags}
              activeCampaignName={bundle?.campaign?.name}
              activeWorldName={(campaignWorld || catalog.activeWorld)?.name}
              activeCharacterName={
                (campaignCharacter || catalog.activeCharacter)?.name
              }
              onClose={() => setShowNotesFlyout(false)}
              onOpenModal={(noteId) => {
                catalog.setNotesModalInitialId(noteId);
                catalog.setShowNotesModal(true);
              }}
              onToggleStar={catalog.handleToggleNoteStar}
              onQuickAdd={catalog.handleQuickAddNote}
              onDeleteNote={catalog.handleDeleteNote}
            />
          )}

          {/* Center Roleplay Stage or Central Home Screen */}
          {bundle && campaignCharacter ? (
            <ChatStage
              bundle={bundle}
              world={campaignWorld}
              character={campaignCharacter}
              pendingLocationOverrideId={turnActions.pendingLocationOverrideId}
              isStreaming={turnActions.isStreaming}
              isPhase4Running={turnActions.isPhase4Running}
              phase3Progress={turnActions.phase3Progress}
              phase4ProgressByTurn={turnActions.phase4ProgressByTurn}
              liveStream={turnActions.liveStream}
              streamError={turnActions.streamError}
              onDismissStreamError={turnActions.dismissStreamError}
              onStopTurn={turnActions.stopTurnStream}
              onOpenSettings={auth.handleOpenModelSettings}
              onRetryPhase5={turnActions.handleRetryPhase5}
              onSendTurn={turnActions.handleSendTurn}
              onCheckoutTurn={turnActions.handleCheckoutTurn}
              onDeleteLastTurn={turnActions.handleDeleteLastTurn}
              scrollTargetTurn={shellModals.scrollTargetTurn}
              focusComposerNonce={shellModals.focusComposerNonce}
              onOpenStoryTimelines={() => {
                layout.closeOverlays();
                shellModals.setStoryModalTab("timelines");
              }}
              showSidebarToggle={layout.showMobileMenuButton}
              isSidebarOpen={layout.isSidebarOpen}
              onToggleSidebar={layout.toggleSidebar}
              isInspectorOpen={layout.isInspectorOpen}
              onToggleInspector={layout.toggleInspector}
              hasInspectorAttention={Boolean(
                turnActions.pendingLocationOverrideId
              )}
              isMobileLayout={layout.tier === "mobile"}
              onUpdateTurnBookmark={turnActions.handleUpdateTurnBookmark}
              onSummarizeTurnForBookmark={
                turnActions.handleSummarizeTurnForBookmark
              }
              onCampaignBundleChange={setBundle}
              onOpenCodex={() => {
                layout.closeOverlays();
                shellModals.setCodexFocusRequest(null);
                shellModals.setCampaignWorldSheetTab("codex");
              }}
              onOpenPartyModal={() => {
                layout.closeOverlays();
                shellModals.setIsPartyModalOpen(true);
              }}
              onOpenMechanicsHelp={shellModals.handleOpenMechanicsGuide}
              onOpenChapterInStory={(chapterId) => {
                layout.closeOverlays();
                shellModals.setStoryInitialChapterId(chapterId);
                shellModals.setStoryModalTab("chapters");
              }}
              onRequestCloseChapter={(turn) => {
                shellModals.setChapterCreateTargetTurnId(turn.id);
              }}
              contextHealthRequest={shellModals.contextHealthRequest}
              memoryConfig={auth.appSettings?.memory_config}
              routingConfig={auth.profileModels?.effective_model_routing ?? null}
              onUpdateCampaignRoutingMode={
                turnActions.handleUpdateCampaignRoutingMode
              }
            />
          ) : (
            <HomeScreen
              personas={catalog.personas}
              characters={catalog.characters}
              worlds={catalog.worlds}
              campaigns={catalog.campaigns}
              activePersona={catalog.activePersona}
              currentUser={auth.currentUser}
              singleUserMode={auth.singleUserMode}
              homeMessages={auth.homeMessages}
              routeNotice={auth.routeNotice}
              onDismissRouteNotice={() => auth.setRouteNotice(null)}
              notesCount={catalog.notes.length}
              onSelectCampaign={(c) => {
                auth.setRouteNotice(null);
                nav.navigateTo({ kind: "campaign", campaignId: c.id });
              }}
              onInspectCharacter={(c) => catalog.setInspectingCharacter(c)}
              onInspectWorld={(w) => catalog.setInspectingWorld(w)}
              onEditPersona={(p) => {
                catalog.setEditingPersona(p);
                catalog.setShowPersonaModal(true);
              }}
              onSetActivePersona={(p) => catalog.handleSetDefaultPersona(p)}
              onNewCampaign={() => {
                if (
                  catalog.worlds.length > 0 &&
                  catalog.characters.length > 0
                ) {
                  catalog.setShowNewCampaignModal(true);
                } else if (catalog.worlds.length === 0) {
                  catalog.setShowWorldWizard(true);
                } else {
                  catalog.setShowCharWizard(true);
                }
              }}
              onNewCharacter={() => catalog.setShowCharWizard(true)}
              onNewWorld={() => catalog.setShowWorldWizard(true)}
              onNewPersona={() => {
                catalog.setEditingPersona(null);
                catalog.setShowPersonaModal(true);
              }}
              onOpenProfile={() => {
                auth.setProfileInitialTab("preferences");
                auth.setProfileInitialSubTab(undefined);
                auth.setProfileInitialOpenWizard(false);
                auth.setShowProfileModal(true);
              }}
              onOpenAdmin={() => {
                auth.setAdminInitialTab("users");
                auth.setAdminInitialOpenWizard(false);
                auth.setShowAdminModal(true);
              }}
              onOpenProviders={handleOpenProviders}
              onOpenGuidedSetup={handleOpenGuidedSetup}
              workspaceGmTrigger={
                <WorkspaceGmTriggerButton
                  variant="home"
                  availability={workspaceGm.availability}
                  isOpen={workspaceGm.isOpen}
                  onClick={() => workspaceGm.toggleDrawer()}
                  onOpenProviders={handleOpenProviders}
                  onOpenGuidedSetup={handleOpenGuidedSetup}
                />
              }
              effectiveActorModel={auth.effectiveActorModel}
              allowUserProviders={allowUserProviders}
              onOpenNotes={() => {
                catalog.setNotesModalInitialId(undefined);
                catalog.setShowNotesModal(true);
              }}
              canInstallApp={pwa.canInstall}
              onInstallApp={pwa.promptInstall}
              onLogout={auth.handleLogout}
              onExportCampaign={(camp) => shellModals.setExportingCampaign(camp)}
              onDeleteCampaign={(camp) =>
                catalog.handleRequestDeleteCampaign(undefined, camp)
              }
              onDeleteCharacter={(char) =>
                catalog.handleRequestDeleteCharacter(undefined, char)
              }
              onDeleteWorld={(w) => catalog.handleRequestDeleteWorld(undefined, w)}
              onUpdateCharacter={(char) => {
                catalog.setSeedUpdateError(null);
                catalog.setSeedUpdateTarget({
                  kind: "character",
                  character: char,
                });
              }}
              onUpdateWorld={(w) => {
                catalog.setSeedUpdateError(null);
                catalog.setSeedUpdateTarget({ kind: "world", world: w });
              }}
              onDeletePersona={(p) =>
                catalog.handleRequestDeletePersona(undefined, p)
              }
              onRefreshData={async () => {
                const [c, w, p, camp] = await Promise.all([
                  api.listCharacters(),
                  api.listWorlds(),
                  api.listPersonas(),
                  api.listCampaigns(),
                ]);
                catalog.setCharacters(c);
                catalog.setWorlds(w);
                catalog.setPersonas(p);
                catalog.setCampaigns(camp);
              }}
              onOpenCharacterWizardWithDraft={(
                draft,
                autoWorld,
                preassignedId,
                mediaWarning
              ) => {
                catalog.setWizardInitialDraft(draft);
                catalog.setWizardInitialWorldDraft(autoWorld);
                catalog.setWizardInitialPreassignedId(preassignedId || null);
                catalog.setWizardInitialMediaWarning(mediaWarning ?? null);
                catalog.setShowCharWizard(true);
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
              pendingLocationOverrideId={turnActions.pendingLocationOverrideId}
              onOverrideLocation={turnActions.handleOverrideLocation}
              onOverridePlayerPhysicalState={
                turnActions.handleOverridePlayerPhysicalState
              }
              onOpenWorldSheet={() => {
                shellModals.setCodexFocusRequest(null);
                shellModals.setCampaignWorldSheetTab("base");
              }}
              onOpenCharacterInCodex={(characterId) => {
                layout.closeOverlays();
                shellModals.setCodexFocusRequest({
                  kind: "character",
                  characterId,
                  initialSubtab: "current",
                  nonce: shellModals.nextCodexFocusNonce(),
                });
                shellModals.setCampaignWorldSheetTab("codex");
              }}
              onOpenPersonaInCodex={(personaId) => {
                layout.closeOverlays();
                shellModals.setCodexFocusRequest({
                  kind: "persona",
                  personaId,
                  nonce: shellModals.nextCodexFocusNonce(),
                });
                shellModals.setCampaignWorldSheetTab("codex");
              }}
              onSaveCampaignMap={turnActions.handleSaveCampaignMap}
              onSaveCampaignLocationLore={
                turnActions.handleSaveCampaignLocationLore
              }
              onSaveCampaignContainerLore={
                turnActions.handleSaveCampaignContainerLore
              }
              onToggleCampaignLoreReveal={
                turnActions.handleToggleCampaignLoreReveal
              }
              onToggleCampaignEdgeReveal={
                turnActions.handleToggleCampaignEdgeReveal
              }
              onSaveCampaignLocationProps={
                turnActions.handleSaveCampaignLocationProps
              }
              onToggleCampaignPropReveal={
                turnActions.handleToggleCampaignPropReveal
              }
              onTransferCampaignProp={turnActions.handleTransferCampaignProp}
              onOpenAddCharacterModal={() =>
                shellModals.setIsAddCharacterModalOpen(true)
              }
              onRemoveLeafAddedCharacter={catalog.handleRemoveLeafAddedCharacter}
              onOpenMechanicsHelp={shellModals.handleOpenMechanicsGuide}
              onSaveWorldToLibrary={() =>
                shellModals.setIsSaveWorldModalOpen(true)
              }
              dismissFullMapNonce={shellModals.dismissFullMapNonce}
              isMutatingLocked={isCampaignMutatingLocked}
            />
          )}

          <CampaignModalsHost
            bundle={bundle}
            setBundle={setBundle}
            campaignWorld={campaignWorld}
            setCampaignWorld={setCampaignWorld}
            campaignCharacter={campaignCharacter}
            setCampaignCharacter={setCampaignCharacter}
            campaignParticipants={campaignParticipants}
            activeLeafTurn={activeLeafTurn}
            isCampaignMutatingLocked={isCampaignMutatingLocked}
            catalog={catalog}
            auth={auth}
            shellModals={shellModals}
            turnActions={turnActions}
            nav={nav}
            pwa={pwa}
            workspaceGm={workspaceGm}
            onOpenProviders={handleOpenProviders}
            onOpenGuidedSetup={handleOpenGuidedSetup}
          />
          <WorkspaceGmDrawer
            isOpen={workspaceGm.isOpen}
            isExpanded={workspaceGm.isExpanded}
            activeContext={workspaceGm.activeContext}
            messages={workspaceGm.messages}
            status={workspaceGm.status}
            isLoading={workspaceGm.isLoading}
            isStreaming={workspaceGm.isStreaming}
            streamingText={workspaceGm.streamingText}
            streamingSources={workspaceGm.streamingSources}
            toolStatus={workspaceGm.toolStatus}
            toolNotice={workspaceGm.toolNotice}
            error={workspaceGm.error}
            clearConfirm={workspaceGm.clearConfirm}
            isClearing={workspaceGm.isClearing}
            copiedId={workspaceGm.copiedId}
            expandedSources={workspaceGm.expandedSources}
            draftText={workspaceGm.draftText}
            pinnedMentions={workspaceGm.pinnedMentions}
            mentionTrigger={workspaceGm.mentionTrigger}
            mentionPopoverOpen={workspaceGm.mentionPopoverOpen}
            mentionItems={workspaceGm.mentionItems}
            mentionLoading={workspaceGm.mentionLoading}
            mentionSelectedIndex={workspaceGm.mentionSelectedIndex}
            textareaRef={workspaceGm.textareaRef}
            onClose={workspaceGm.closeDrawer}
            onToggleExpanded={workspaceGm.toggleExpanded}
            onClearActiveContext={workspaceGm.clearActiveContext}
            onClearChat={() => void workspaceGm.handleClearChat()}
            onCopyMessage={workspaceGm.copyMessage}
            onToggleSources={workspaceGm.toggleSources}
            onOpenMechanicsHelp={
              bundle ? shellModals.handleOpenMechanicsGuide : undefined
            }
            onDismissToolNotice={workspaceGm.dismissToolNotice}
            onDismissError={workspaceGm.dismissError}
            onSendMessage={() => void workspaceGm.sendMessage()}
            onStopStreaming={workspaceGm.stopStreaming}
            onDraftChange={workspaceGm.handleDraftChange}
            onDraftCursorChange={workspaceGm.handleDraftCursorChange}
            onSelectCategory={workspaceGm.handleSelectCategory}
            onSelectCandidate={workspaceGm.handleSelectCandidate}
            onPopCategoryToBrowse={workspaceGm.handlePopCategoryToBrowse}
            onDismissMentionPopover={workspaceGm.dismissMentionPopover}
            onSetMentionSelectedIndex={workspaceGm.setMentionSelectedIndex}
            onRemovePinnedMention={workspaceGm.handleRemovePinnedMention}
            onInsertAtTrigger={workspaceGm.insertAtTrigger}
          />
        </div>
  );
}

export const App: React.FC = () => (
  <NavigationHistoryProvider>
    <AppShell />
  </NavigationHistoryProvider>
);
