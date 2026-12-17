import React, { useCallback, useRef, useState } from "react";
import { api } from "../api";
import type { useAppAuthAndBootstrap } from "../hooks/useAppAuthAndBootstrap";
import type { UseCampaignLazyTurnsResult } from "../hooks/useCampaignLazyTurns";
import { useCampaignShellModals } from "../hooks/useCampaignShellModals";
import { useSpatialAccessActions } from "../hooks/useSpatialAccessActions";
import type { useCampaignTurnActions } from "../hooks/useCampaignTurnActions";
import type { usePwaLifecycle } from "../hooks/usePwaLifecycle";
import type { useResponsiveCampaignLayout } from "../hooks/useResponsiveCampaignLayout";
import type { useWorkspaceCatalogAndNotes } from "../hooks/useWorkspaceCatalogAndNotes";
import { useWorkspaceGm } from "../hooks/useWorkspaceGm";
import { useWorkspaceGmDrawerResize } from "../hooks/useWorkspaceGmDrawerResize";
import { useWorkspaceGmProposals } from "../hooks/useWorkspaceGmProposals";
import { useWorkspaceModalSync } from "../hooks/useWorkspaceModalSync";
import type { useNavigationHistory } from "../providers/NavigationHistoryContext";
import type {
  CampaignStateBundle,
  CharacterRecord,
  UserProfile,
  WorldRecord,
} from "../types";
import { getShellClassNames } from "../utils/campaignLayout";
import { getActiveParties } from "../utils/partyHelpers";
import { AppSidebar } from "./AppSidebar";
import { CampaignModalsHost } from "./CampaignModalsHost";
import { ChatStage } from "./ChatStage";
import { HomeScreen } from "./HomeScreen";
import { LiveInspector } from "./LiveInspector";
import { NotesFlyout } from "./NotesDrawer";
import { WorkspaceGmDrawer, WorkspaceGmTriggerButton } from "./workspaceGm";

export interface AppAuthenticatedWorkspaceProps {
  currentUser: UserProfile;
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  campaignWorld: WorldRecord | null;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  campaignCharacter: CharacterRecord | null;
  setCampaignCharacter: React.Dispatch<React.SetStateAction<CharacterRecord | null>>;
  campaignParticipants: CharacterRecord[];
  activeLeafTurn: CampaignStateBundle["active_branch_turns"][number] | null;
  isCampaignMutatingLocked: boolean;
  catalog: ReturnType<typeof useWorkspaceCatalogAndNotes>;
  auth: ReturnType<typeof useAppAuthAndBootstrap>;
  layout: ReturnType<typeof useResponsiveCampaignLayout>;
  shellModals: ReturnType<typeof useCampaignShellModals>;
  turnActions: ReturnType<typeof useCampaignTurnActions>;
  lazyTurns?: UseCampaignLazyTurnsResult;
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

export const AppAuthenticatedWorkspace: React.FC<AppAuthenticatedWorkspaceProps> = ({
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
  lazyTurns,
  nav,
  pwa,
  storyMetrics,
  showNotesFlyout,
  setShowNotesFlyout,
}) => {
  const allowUserProviders = Boolean(
    auth.profileModels?.allow_user_providers ?? auth.appSettings?.allow_user_providers
  );
  const [isEditingTurn, setIsEditingTurn] = useState(false);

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

  const spatialAccessActions = useSpatialAccessActions({
    campaignId: bundle?.campaign.id,
    setBundle,
  });

  const modalSync = useWorkspaceModalSync({
    worldInspectorId: catalog.inspectingWorld?.id ?? null,
    characterInspectorId: catalog.inspectingCharacter?.id ?? null,
    personaEditorId: catalog.editingPersona?.id ?? null,
    notesModalOpen: catalog.showNotesModal,
    profileModalOpen: auth.showProfileModal,
    adminModalOpen: auth.showAdminModal,
    refreshWorlds: async () => {
      const wList = await api.listWorlds();
      catalog.setWorlds(wList);
      return wList;
    },
    refreshCharacters: async () => {
      const cList = await api.listCharacters();
      catalog.setCharacters(cList);
      return cList;
    },
    refreshPersonas: async () => {
      const pList = await api.listPersonas();
      catalog.setPersonas(pList);
      return pList;
    },
    refreshNotes: async () => {
      const nList = await api.listNotes();
      catalog.setNotes(nList);
    },
    refreshAppSettings: async () => {
      const cfg = await api.getSettings().catch(() => null);
      if (cfg) {
        auth.setAppSettings(cfg);
      }
    },
    refreshProfileModels: async () => {
      const pm = await api.getProfileModels().catch(() => null);
      if (pm) {
        auth.setProfileModels(pm);
      }
    },
    refreshAuthStatus: auth.refreshAuthStatus,
    refreshWorkspaceGmStatus: () => workspaceGm.refreshStatus(true),
    onWorldSynced: (freshWorld, { oldId, forked }) => {
      if (!freshWorld) return;
      if (catalog.activeWorld?.id === oldId || catalog.activeWorld?.id === freshWorld.id) {
        catalog.setActiveWorld(freshWorld);
      }
      if (
        catalog.inspectingWorld?.id === oldId ||
        catalog.inspectingWorld?.id === freshWorld.id
      ) {
        catalog.setInspectingWorld(freshWorld);
      }
      if (!forked && campaignWorld?.id === freshWorld.id) {
        setCampaignWorld(freshWorld);
      }
    },
    onCharacterSynced: (freshChar, { oldId, forked }) => {
      if (!freshChar) return;
      if (
        catalog.activeCharacter?.id === oldId ||
        catalog.activeCharacter?.id === freshChar.id
      ) {
        catalog.setActiveCharacter(freshChar);
      }
      if (
        catalog.inspectingCharacter?.id === oldId ||
        catalog.inspectingCharacter?.id === freshChar.id
      ) {
        catalog.setInspectingCharacter(freshChar);
      }
      if (!forked && campaignCharacter?.id === freshChar.id) {
        setCampaignCharacter(freshChar);
      }
    },
    onPersonaSynced: (freshPersona) => {
      if (!freshPersona) return;
      if (catalog.activePersona?.id === freshPersona.id) {
        catalog.handleSetDefaultPersona(freshPersona);
      }
      if (catalog.editingPersona?.id === freshPersona.id) {
        catalog.setEditingPersona(freshPersona);
      }
    },
    remapActiveContextId: workspaceGm.remapActiveContextId,
  });

  const shellRef = useRef<HTMLDivElement | null>(null);
  const workspaceGmResize = useWorkspaceGmDrawerResize({
    shellRef,
    isDesktop: layout.tier === "desktop",
  });
  const workspaceGmVisible = workspaceGm.isOpen && !workspaceGm.isClosing;

  const proposals = useWorkspaceGmProposals({
    openModalState: modalSync.openModalState,
    replaceMessageProposal: workspaceGm.replaceMessageProposal,
    onProposalApplied: modalSync.handleProposalApplied,
  });

  return (
    <div
      ref={shellRef}
      className={getShellClassNames(
        layout,
        Boolean(bundle),
        workspaceGmVisible,
        workspaceGmResize.isResizing
      )}
      style={
        {
          "--workspace-gm-width": `${workspaceGmResize.width}px`,
        } as React.CSSProperties
      }
    >
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>
      {bundle && layout.showBackdrop && (
        <div className="drawer-backdrop" onClick={layout.closeOverlays} aria-hidden="true" />
      )}

      <AppSidebar
        mode={layout.leftMode}
        onToggleCollapse={layout.toggleSidebar}
        onCloseOverlay={layout.closeOverlays}
        bundle={bundle}
        worldName={campaignWorld?.name}
        codexCount={
          bundle?.world_lore_nodes?.length ?? campaignWorld?.lore_nodes.length ?? 0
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

      {showNotesFlyout && (
        <NotesFlyout
          isOpen={showNotesFlyout}
          notes={catalog.notes}
          contextTags={catalog.noteContextTags}
          activeCampaignName={bundle?.campaign?.name}
          activeWorldName={(campaignWorld || catalog.activeWorld)?.name}
          activeCharacterName={(campaignCharacter || catalog.activeCharacter)?.name}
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

      {bundle ? (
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
          hasInspectorAttention={Boolean(turnActions.pendingLocationOverrideId)}
          isMobileLayout={layout.tier === "mobile"}
          onUpdateTurnBookmark={turnActions.handleUpdateTurnBookmark}
          onSummarizeTurnForBookmark={turnActions.handleSummarizeTurnForBookmark}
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
          dirtyChapterId={shellModals.dirtyChapterId}
          pendingGmChapterLaunch={shellModals.pendingGmChapterLaunch}
          onConsumeGmChapterLaunch={() =>
            shellModals.setPendingGmChapterLaunch(null)
          }
          onChapterUpdated={(chapter) => {
            setBundle((prev) =>
              prev
                ? {
                    ...prev,
                    chapters: prev.chapters?.map((c) =>
                      c.id === chapter.id ? chapter : c
                    ),
                  }
                : prev
            );
          }}
          lazyTurns={lazyTurns}
          contextHealthRequest={shellModals.contextHealthRequest}
          memoryConfig={auth.appSettings?.memory_config}
          actorProfile={
            auth.profileModels?.effective_actor_profile ??
            auth.appSettings?.actor_profile ??
            null
          }
          routingConfig={auth.profileModels?.effective_model_routing ?? null}
          onUpdateCampaignRoutingMode={turnActions.handleUpdateCampaignRoutingMode}
          onPatchCampaignWorldSettings={turnActions.handleUpdateCampaignWorldSettings}
          onEditingTurnChange={setIsEditingTurn}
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
            if (catalog.worlds.length > 0 && catalog.characters.length > 0) {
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
              isOpen={workspaceGmVisible}
              isStreaming={workspaceGm.isStreaming}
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
          onDeleteCampaign={(camp) => catalog.handleRequestDeleteCampaign(undefined, camp)}
          onDeleteCharacter={(char) => catalog.handleRequestDeleteCharacter(undefined, char)}
          onDeleteWorld={(w) => catalog.handleRequestDeleteWorld(undefined, w)}
          onUpdateCharacter={(char) => {
            catalog.setSeedUpdateError(null);
            catalog.setSeedUpdateTarget({ kind: "character", character: char });
          }}
          onUpdateWorld={(w) => {
            catalog.setSeedUpdateError(null);
            catalog.setSeedUpdateTarget({ kind: "world", world: w });
          }}
          onDeletePersona={(p) => catalog.handleRequestDeletePersona(undefined, p)}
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
          onOpenCharacterWizardWithDraft={(draft, autoWorld, preassignedId, mediaWarning) => {
            catalog.setWizardInitialDraft(draft);
            catalog.setWizardInitialWorldDraft(autoWorld);
            catalog.setWizardInitialPreassignedId(preassignedId || null);
            catalog.setWizardInitialMediaWarning(mediaWarning ?? null);
            catalog.setShowCharWizard(true);
          }}
        />
      )}

      {bundle && campaignWorld && (
        <LiveInspector
          mode={layout.rightMode}
          onClose={layout.toggleInspector}
          bundle={bundle}
          world={campaignWorld}
          character={campaignCharacter}
          participants={campaignParticipants}
          pendingLocationOverrideId={turnActions.pendingLocationOverrideId}
          onOverrideLocation={turnActions.handleOverrideLocation}
          onOverridePlayerPhysicalState={turnActions.handleOverridePlayerPhysicalState}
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
          onSaveCampaignLocationLore={turnActions.handleSaveCampaignLocationLore}
          onSaveCampaignContainerLore={turnActions.handleSaveCampaignContainerLore}
          onToggleCampaignLoreReveal={turnActions.handleToggleCampaignLoreReveal}
          onToggleCampaignEdgeReveal={turnActions.handleToggleCampaignEdgeReveal}
          onSaveCampaignLocationProps={turnActions.handleSaveCampaignLocationProps}
          onToggleCampaignPropReveal={turnActions.handleToggleCampaignPropReveal}
          onTransferCampaignProp={turnActions.handleTransferCampaignProp}
          onOpenAddCharacterModal={() => shellModals.setIsAddCharacterModalOpen(true)}
          onRemoveLeafAddedCharacter={catalog.handleRemoveLeafAddedCharacter}
          onOpenMechanicsHelp={shellModals.handleOpenMechanicsGuide}
          onSaveWorldToLibrary={() => shellModals.setIsSaveWorldModalOpen(true)}
          dismissFullMapNonce={shellModals.dismissFullMapNonce}
          isMutatingLocked={isCampaignMutatingLocked}
          isTurnBusy={
            isCampaignMutatingLocked ||
            turnActions.isStreaming ||
            turnActions.isPhase4Running
          }
          isEditingTurn={isEditingTurn}
          onSendTurn={turnActions.handleSendTurn}
          onUpdateEdgeBranchLock={spatialAccessActions.handleUpdateEdgeBranchLock}
          onKnockExit={
            isCampaignMutatingLocked || turnActions.isStreaming
              ? undefined
              : (locationName, locationId) => {
                  void turnActions.handleSendTurn({
                    userMessage: `/knock ${locationName}`,
                    diceMode: "auto",
                    thresholdTargetLocationId: locationId,
                  });
                }
          }
        />
      )}

      <CampaignModalsHost
        bundle={bundle}
        setBundle={setBundle}
        spatialAccessActions={spatialAccessActions}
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
        modalSync={modalSync.modalSyncBindings}
        onOpenProviders={handleOpenProviders}
        onOpenGuidedSetup={handleOpenGuidedSetup}
      />

      <WorkspaceGmDrawer
        isOpen={workspaceGm.isOpen}
        isClosing={workspaceGm.isClosing}
        isOverlay={layout.tier !== "desktop"}
        drawerWidth={workspaceGmResize.width}
        minWidth={workspaceGmResize.minWidth}
        maxWidth={workspaceGmResize.maxWidth}
        isResizing={workspaceGmResize.isResizing}
        onResizePointerDown={workspaceGmResize.handlePointerDown}
        onResizeDoubleClick={workspaceGmResize.handleDoubleClick}
        onResizeKeyDown={workspaceGmResize.handleKeyDown}
        activeContext={workspaceGm.activeContext}
        messages={workspaceGm.messages}
        status={workspaceGm.status}
        isLoading={workspaceGm.isLoading}
        isStreaming={workspaceGm.isStreaming}
        streamingText={workspaceGm.streamingText}
        streamingSources={workspaceGm.streamingSources}
        streamingProposals={workspaceGm.streamingProposals}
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
        busyProposalIds={proposals.busyProposalIds}
        proposalErrors={proposals.proposalErrors}
        onApplyProposal={proposals.applyProposal}
        onDismissProposal={proposals.dismissProposal}
        onClearProposalError={proposals.clearProposalError}
        onClose={workspaceGm.closeDrawer}
        onClearActiveContext={workspaceGm.clearActiveContext}
        onClearChat={() => void workspaceGm.handleClearChat()}
        onCopyMessage={workspaceGm.copyMessage}
        onToggleSources={workspaceGm.toggleSources}
        onOpenMechanicsHelp={bundle ? shellModals.handleOpenMechanicsGuide : undefined}
        onDismissToolNotice={workspaceGm.dismissToolNotice}
        onDismissError={workspaceGm.dismissError}
        canRetryFailedMessage={Boolean(workspaceGm.failedPrompt)}
        onRetryFailedMessage={workspaceGm.retryFailedMessage}
        onEditFailedMessage={workspaceGm.restoreFailedMessageToDraft}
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
};
