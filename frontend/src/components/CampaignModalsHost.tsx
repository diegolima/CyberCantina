import React, { useMemo } from "react";
import { api } from "../api";
import type { useAppAuthAndBootstrap } from "../hooks/useAppAuthAndBootstrap";
import type { useCampaignShellModals } from "../hooks/useCampaignShellModals";
import type { useSpatialAccessActions } from "../hooks/useSpatialAccessActions";
import type { useCampaignTurnActions } from "../hooks/useCampaignTurnActions";
import type { usePwaLifecycle } from "../hooks/usePwaLifecycle";
import type { useWorkspaceCatalogAndNotes } from "../hooks/useWorkspaceCatalogAndNotes";
import type { UseWorkspaceGmReturn } from "../hooks/useWorkspaceGm";
import type { WorkspaceModalSyncBindings } from "../hooks/useWorkspaceModalSync";
import type { useNavigationHistory } from "../providers/NavigationHistoryContext";
import type {
  CampaignStateBundle,
  CharacterRecord,
  PersonaTurnStateSnapshot,
  TurnNodeRecord,
  WorldRecord,
} from "../types";
import {
  buildWorldInspectorModalKey,
  DEFAULT_PERSONA_STORAGE_KEY,
} from "../utils/appShellHelpers";
import { formatPartyActionTurnMessage } from "../utils/partyCommand";
import { getActiveParties } from "../utils/partyHelpers";
import {
  resolveActivePovActorId,
  resolveActivePovDisplayName,
  resolveActorBypassBlockedLinks,
  resolveBundleDiscoveredState,
  resolveCampaignPersonaActorId,
} from "../utils/actorIdentity";
import { getActiveBranchTreeNodes } from "../utils/turnTree";
import { resolveActiveCampaignCharacterStates } from "../utils/mapPresence";
import { AppModals } from "./AppModals";
import { ExportCampaignModal } from "./ExportCampaignModal";
import { SaveWorldFromCampaignModal } from "./SaveWorldFromCampaignModal";
import { AddCampaignCharacterModal } from "./inspector/AddCampaignCharacterModal";
import { PartyManagementModal } from "./party/PartyManagementModal";
import { NavigationGuardModal } from "./shared/NavigationGuardModal";
import { PwaUpdateBanner } from "./shared/PwaUpdateBanner";
import { ChapterCreateModal } from "./story/ChapterCreateModal";
import { StoryModal } from "./story/StoryModal";
import { buildCampaignCharacterEntries } from "./world/codexHelpers";
import { WorldInspectorModal } from "./world/WorldInspectorModal";

const EMPTY_STRING_ARRAY: string[] = [];

export interface CampaignModalsHostProps {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  campaignWorld: WorldRecord | null;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  campaignCharacter: CharacterRecord | null;
  setCampaignCharacter: React.Dispatch<
    React.SetStateAction<CharacterRecord | null>
  >;
  campaignParticipants: CharacterRecord[];
  activeLeafTurn: TurnNodeRecord | null;
  isCampaignMutatingLocked: boolean;
  catalog: ReturnType<typeof useWorkspaceCatalogAndNotes>;
  auth: ReturnType<typeof useAppAuthAndBootstrap>;
  shellModals: ReturnType<typeof useCampaignShellModals>;
  turnActions: ReturnType<typeof useCampaignTurnActions>;
  nav: ReturnType<typeof useNavigationHistory>;
  pwa: ReturnType<typeof usePwaLifecycle>;
  workspaceGm?: UseWorkspaceGmReturn;
  modalSync?: WorkspaceModalSyncBindings;
  spatialAccessActions?: ReturnType<typeof useSpatialAccessActions>;
  onOpenProviders?: () => void;
  onOpenGuidedSetup?: () => void;
}

export const CampaignModalsHost: React.FC<CampaignModalsHostProps> = ({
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
  shellModals,
  turnActions,
  nav,
  pwa,
  workspaceGm,
  modalSync,
  spatialAccessActions,
  onOpenProviders,
  onOpenGuidedSetup,
}) => {
  const liftedCodexCharacters = useMemo(
    () =>
      bundle
        ? buildCampaignCharacterEntries(
            bundle,
            campaignCharacter,
            campaignParticipants,
            { includeActivePovCharacter: true }
          )
        : [],
    [bundle, campaignCharacter, campaignParticipants]
  );
  const activeDiscovery = useMemo(
    () => (bundle ? resolveBundleDiscoveredState(bundle) : null),
    [bundle]
  );
  const activePovActorId = bundle ? resolveActivePovActorId(bundle.campaign) : null;
  const personaCharacterId = bundle
    ? resolveCampaignPersonaActorId(bundle.campaign)
    : null;
  const modalPersonaTurnState = useMemo<PersonaTurnStateSnapshot | null>(() => {
    if (!bundle) return null;
    if (
      activePovActorId &&
      personaCharacterId &&
      activePovActorId !== personaCharacterId
    ) {
      const personaLeafState = bundle.character_states?.[personaCharacterId];
      if (personaLeafState) {
        return {
          turn_id: personaLeafState.turn_id,
          equipped: (personaLeafState.equipped ?? []).map((it) => ({
            id: it.id,
            name: it.name,
            note: it.note,
            directives: it.directives ?? "",
            flags: it.flags,
            lore_id: it.lore_id ?? null,
            is_secret: Boolean(it.is_secret),
            trigger_keywords: it.trigger_keywords ?? [],
            unlocks_links: it.unlocks_links,
          })),
          inventory: (personaLeafState.inventory ?? []).map((it) => ({
            id: it.id,
            name: it.name,
            note: it.note,
            directives: it.directives ?? "",
            flags: it.flags,
            lore_id: it.lore_id ?? null,
            is_secret: Boolean(it.is_secret),
            trigger_keywords: it.trigger_keywords ?? [],
            unlocks_links: it.unlocks_links,
          })),
          physical_stance: personaLeafState.physical_stance,
          physical_context: personaLeafState.physical_context,
          player_bypass_blocked_links: personaLeafState.bypass_blocked_links,
        };
      }
    }
    return bundle.current_persona_turn_state ?? null;
  }, [bundle, activePovActorId, personaCharacterId]);

  if (!auth.currentUser) {
    return null;
  }

  return (
    <>
      {/* Lifted Campaign Story & Branch Graph Modal */}
      {bundle && shellModals.storyModalTab !== null && (
        <StoryModal
          isOpen={shellModals.storyModalTab !== null}
          initialTab={shellModals.storyModalTab}
          initialChapterId={shellModals.storyInitialChapterId}
          pendingChapterStream={shellModals.pendingChapterStream}
          onClearPendingChapterStream={() =>
            shellModals.setPendingChapterStream(null)
          }
          onCampaignBundleChange={setBundle}
          routingConfig={auth.profileModels?.effective_model_routing ?? null}
          chapterModelDefaults={{
            chapterActorProfile:
              auth.profileModels?.effective_chapter_actor_profile ?? null,
            primaryActorModel:
              auth.profileModels?.effective_actor_profile.model ?? null,
          }}
          onOpenNewChapterModal={() => {
            shellModals.setChapterCreateTargetTurnId("");
          }}
          onClose={() => {
            shellModals.setStoryModalTab(null);
            shellModals.setStoryInitialChapterId(null);
            shellModals.setPendingChapterStream(null);
          }}
          bundle={bundle}
          isMutatingLocked={turnActions.isStreaming || turnActions.isPhase4Running}
          onZoomToTurn={shellModals.handleZoomToStoryTurn}
          onSwitchTimeline={shellModals.handleSwitchStoryTimeline}
          onBranchFromTurn={shellModals.handleBranchFromStoryTurn}
          onDeleteTurnSubtree={turnActions.handleDeleteTurnSubtree}
          onUpdateMajorEvent={turnActions.handleUpdateCampaignMajorEvent}
          onDeleteMajorEvent={turnActions.handleDeleteCampaignMajorEvent}
          onOpenMajorEventInCodex={shellModals.handleOpenStoryMajorEventInCodex}
          onOpenMechanicsHelp={shellModals.handleOpenMechanicsGuide}
          onOpenEpisodicMemory={() => {
            shellModals.setStoryModalTab(null);
            shellModals.setStoryInitialChapterId(null);
            shellModals.setPendingChapterStream(null);
            shellModals.setContextHealthRequest({
              tab: "episodic_memory",
              nonce: Date.now(),
            });
          }}
          onDirtyChapterChange={shellModals.setDirtyChapterId}
          onAskNeuromancerChapter={shellModals.launchGmForChapter}
        />
      )}

      {bundle && shellModals.chapterCreateTargetTurnId !== null && (
        <ChapterCreateModal
          isOpen={shellModals.chapterCreateTargetTurnId !== null}
          campaignId={bundle.campaign.id}
          turns={getActiveBranchTreeNodes(bundle)}
          chapters={bundle.chapters ?? []}
          initialEndTurnId={shellModals.chapterCreateTargetTurnId || null}
          isBusy={turnActions.isStreaming || turnActions.isPhase4Running}
          routingConfig={auth.profileModels?.effective_model_routing ?? null}
          chapterModelDefaults={{
            chapterActorProfile:
              auth.profileModels?.effective_chapter_actor_profile ?? null,
            primaryActorModel:
              auth.profileModels?.effective_actor_profile.model ?? null,
          }}
          onClose={() => shellModals.setChapterCreateTargetTurnId(null)}
          onCreatedManual={(updatedBundle) => {
            setBundle(updatedBundle);
            shellModals.setChapterCreateTargetTurnId(null);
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
            shellModals.setChapterCreateTargetTurnId(null);
            shellModals.setStoryInitialChapterId(chapterId);
            shellModals.setPendingChapterStream({
              chapterId,
              povMode,
              lengthPreset,
              steeringNote,
              keepExistingTitle,
              overwriteUserEdits: true,
              routingMode,
              routingRuleId,
            });
            shellModals.setStoryModalTab("chapters");
          }}
        />
      )}

      {/* Running Campaign Export Modal */}
      {shellModals.exportingCampaign && (
        <ExportCampaignModal
          campaign={shellModals.exportingCampaign}
          onClose={() => shellModals.setExportingCampaign(null)}
        />
      )}

      {/* Save World to Library from Running Campaign Modal */}
      {bundle && shellModals.isSaveWorldModalOpen && (
        <SaveWorldFromCampaignModal
          campaignId={bundle.campaign.id}
          isOpen={shellModals.isSaveWorldModalOpen}
          onClose={() => shellModals.setIsSaveWorldModalOpen(false)}
          onWorldSaved={async (result) => {
            const wList = await api.listWorlds();
            catalog.setWorlds(wList);
            if (result.mode === "update_existing") {
              const cList = await api.listCharacters();
              catalog.setCharacters(cList);
            }
          }}
          onEditSavedWorld={(savedWorld) => {
            shellModals.setIsSaveWorldModalOpen(false);
            shellModals.setCampaignWorldSheetTab(null);
            shellModals.setCodexFocusRequest(null);
            shellModals.setDismissFullMapNonce((n) => n + 1);
            auth.handleCloseCampaign();
            catalog.setInspectingWorld(savedWorld);
          }}
          onStartNewCampaignWithWorld={(savedWorld) => {
            shellModals.setIsSaveWorldModalOpen(false);
            shellModals.setCampaignWorldSheetTab(null);
            shellModals.setCodexFocusRequest(null);
            shellModals.setDismissFullMapNonce((n) => n + 1);
            catalog.setNewCampaignInitialWorldId(savedWorld.id);
            catalog.setShowNewCampaignModal(true);
          }}
        />
      )}

      {/* Lifted Campaign World Sheet / Codex Modal (rendered outside inspector container) */}
      {bundle &&
        campaignWorld &&
        shellModals.campaignWorldSheetTab !== null && (
          <WorldInspectorModal
            key={buildWorldInspectorModalKey(
              bundle.campaign.id,
              shellModals.campaignWorldSheetTab
            )}
            world={{
              ...campaignWorld,
              containers: bundle.containers ?? campaignWorld.containers ?? [],
              locations: bundle.visible_locations,
              edges: bundle.visible_edges ?? campaignWorld.edges,
              lore_nodes: bundle.world_lore_nodes ?? campaignWorld.lore_nodes,
            }}
            mode="campaign"
            initialTab={shellModals.campaignWorldSheetTab}
            initialCodexFocus={shellModals.codexFocusRequest}
            onReturnToStoryMajorEvents={shellModals.handleReturnToStoryMajorEvents}
            campaignId={bundle.campaign.id}
            isSlimBundle={bundle.bundle_mode === "slim"}
            activePersona={bundle.campaign.persona_snapshot ?? null}
            activePersonaTurnState={modalPersonaTurnState}
            activePovTurnState={bundle.current_persona_turn_state ?? null}
            campaignCharacters={liftedCodexCharacters}
            activeBranchTurns={bundle.active_branch_turns}
            activeLocationId={bundle.active_location.id}
            visitedContainerIds={
              activeDiscovery?.visited_container_ids ?? EMPTY_STRING_ARRAY
            }
            revealedLoreIds={
              activeDiscovery?.revealed_lore_ids ?? EMPTY_STRING_ARRAY
            }
            revealedEdgeIds={
              activeDiscovery?.revealed_edge_ids ?? EMPTY_STRING_ARRAY
            }
            revealedPropIds={
              activeDiscovery?.revealed_prop_ids ?? EMPTY_STRING_ARRAY
            }
            visitedLocationIds={
              activeDiscovery?.visited_location_ids ?? EMPTY_STRING_ARRAY
            }
            metCharacterIds={
              activeDiscovery?.met_character_ids ?? EMPTY_STRING_ARRAY
            }
            activePovActorId={activePovActorId}
            personaCharacterId={personaCharacterId}
            parties={getActiveParties(bundle)}
            characterStates={resolveActiveCampaignCharacterStates(
              bundle,
              campaignCharacter?.id ?? undefined
            )}
            characterRecords={{
              ...Object.fromEntries(campaignParticipants.map((p) => [p.id, p])),
              ...(bundle.character_records ?? {}),
            }}
            worldTimestamp={bundle.current_world_snapshot.world_timestamp}
            campaignWorldSettings={bundle.campaign.world_settings}
            appSettings={auth.appSettings}
            isAdmin={auth.currentUser.role === "admin"}
            isMutatingLocked={isCampaignMutatingLocked}
            onSaveCampaignWorldSettings={
              turnActions.handleUpdateCampaignWorldSettings
            }
            onSaveCampaignWorldLore={turnActions.handleSaveCampaignWorldLore}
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
            onSaveCampaignMap={turnActions.handleSaveCampaignMap}
            onToggleItemEquip={turnActions.handleToggleItemEquip}
            onMutatePersonaItem={turnActions.handleMutatePersonaItem}
            onUpdateCampaignMemories={turnActions.handleUpdateCampaignMemories}
            onOverrideCharacterLocation={
              turnActions.handleOverrideCharacterLocation
            }
            onOverrideCharacterPhysicalState={
              turnActions.handleOverrideCharacterPhysicalState
            }
            onOverrideCharacterObjective={
              turnActions.handleOverrideCharacterObjective
            }
            onOverridePlayerPhysicalState={
              turnActions.handleOverridePlayerPhysicalState
            }
            campaignPrimaryCharacterId={bundle.campaign.character_id ?? undefined}
            leafTurn={activeLeafTurn}
            onOpenAddCharacterModal={() =>
              shellModals.setIsAddCharacterModalOpen(true)
            }
            onRemoveLeafAddedCharacter={catalog.handleRemoveLeafAddedCharacter}
            onPatchCharacterMovementPlan={
              turnActions.handlePatchCharacterMovementPlan
            }
            onSuggestMovementPlan={(payload) =>
              api.suggestCampaignMovementPlan(bundle.campaign.id, payload)
            }
            onOpenPartyModal={shellModals.handleOpenPartyModal}
            onSaveWorldToLibrary={() =>
              shellModals.setIsSaveWorldModalOpen(true)
            }
            edgeBlockOverrides={bundle.current_world_snapshot.edge_block_overrides ?? undefined}
            onUpdateEdgeBranchLock={spatialAccessActions?.handleUpdateEdgeBranchLock}
            onUpdatePlayerAccess={spatialAccessActions?.handleUpdatePlayerAccess}
            isUpdatingAccess={spatialAccessActions?.isUpdatingAccess}
            accessActionError={spatialAccessActions?.accessActionError}
            onClose={() => {
              shellModals.setCampaignWorldSheetTab(null);
              shellModals.setCodexFocusRequest(null);
            }}
            onSaved={(_updatedWorld, closeModal = true) => {
              if (closeModal) {
                shellModals.setCampaignWorldSheetTab(null);
                shellModals.setCodexFocusRequest(null);
              }
            }}
          />
        )}

      {/* Lifted Mid-Campaign Add Character Modal */}
      {bundle && campaignWorld && shellModals.isAddCharacterModalOpen && (
        <AddCampaignCharacterModal
          isOpen={shellModals.isAddCharacterModalOpen}
          onClose={() => shellModals.setIsAddCharacterModalOpen(false)}
          bundle={bundle}
          allCharacters={catalog.characters}
          worlds={catalog.worlds}
          branchTurns={getActiveBranchTreeNodes(bundle)}
          isMutatingLocked={isCampaignMutatingLocked}
          onSubmit={catalog.handleAddCampaignCharacter}
          onSuggestMovementPlan={(payload) =>
            api.suggestCampaignMovementPlan(bundle.campaign.id, payload)
          }
        />
      )}

      {/* Lifted Party Management Modal */}
      {bundle &&
        campaignWorld &&
        shellModals.isPartyModalOpen &&
        (() => {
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
              isOpen={shellModals.isPartyModalOpen}
              onClose={() => shellModals.setIsPartyModalOpen(false)}
              campaignId={bundle.campaign.id}
              parties={activeParties}
              activeLocationId={bundle.active_location.id}
              containers={campaignWorld.containers ?? []}
              locations={bundle.visible_locations}
              edges={bundle.visible_edges}
              revealedEdgeIds={
                activeDiscovery?.revealed_edge_ids ??
                EMPTY_STRING_ARRAY
              }
              visitedLocationIds={
                activeDiscovery?.visited_location_ids ??
                EMPTY_STRING_ARRAY
              }
              unlockLore={bundle.campaign.world_settings?.unlock_lore ?? false}
              presentCharacterIds={bundle.present_character_ids ?? []}
              characterRecords={charRecordMap}
              characterStates={bundle.character_states ?? {}}
              worldTimestamp={bundle.current_world_snapshot.world_timestamp}
              personaName={resolveActivePovDisplayName(bundle, "") || null}
              activePovActorId={activePovActorId}
              personaCharacterId={personaCharacterId}
              isMutatingLocked={
                turnActions.isStreaming || turnActions.isPhase4Running
              }
              onSubmitPartyTurn={(action) => {
                void turnActions.handleSendTurn({
                  userMessage: formatPartyActionTurnMessage(action, nameMap),
                  diceMode: "auto",
                  partyAction: action,
                });
              }}
              onOverrideLocation={turnActions.handleOverrideLocation}
              onOverrideCharacterLocation={
                turnActions.handleOverrideCharacterLocation
              }
              onOverridePartyLocation={
                turnActions.handleOverridePartyLocation
              }
              onCreateNpcParty={turnActions.handleCreateNpcParty}
              onDisbandNpcParty={turnActions.handleDisbandParty}
              onPatchPartyMovementPlan={turnActions.handlePatchPartyMovementPlan}
              onPatchCharacterMovementPlan={
                turnActions.handlePatchCharacterMovementPlan
              }
              onSuggestMovementPlan={(payload) =>
                api.suggestCampaignMovementPlan(bundle.campaign.id, payload)
              }
              initialFocusPartyId={shellModals.partyModalFocusPartyId}
              focusNonce={shellModals.partyModalFocusNonce}
              onOpenCharacterSchedule={shellModals.handleOpenCharacterSchedule}
              onOpenMechanicsHelp={shellModals.handleOpenMechanicsGuide}
              edgeBlockOverrides={bundle.current_world_snapshot.edge_block_overrides ?? undefined}
              playerBypassBlockedLinks={resolveActorBypassBlockedLinks({
                characterStates: bundle.character_states,
                activePovActorId,
                personaTurnState: bundle.current_persona_turn_state,
              })}
              onUpdatePlayerAccess={spatialAccessActions?.handleUpdatePlayerAccess}
              isUpdatingAccess={spatialAccessActions?.isUpdatingAccess}
              accessActionError={spatialAccessActions?.accessActionError}
            />
          );
        })()}

      {/* Modals */}
      <AppModals
        DEFAULT_PERSONA_STORAGE_KEY={DEFAULT_PERSONA_STORAGE_KEY}
        currentUser={auth.currentUser}
        setCurrentUser={auth.setCurrentUser}
        singleUserMode={auth.singleUserMode}
        worlds={catalog.worlds}
        setWorlds={catalog.setWorlds}
        characters={catalog.characters}
        setCharacters={catalog.setCharacters}
        personas={catalog.personas}
        setPersonas={catalog.setPersonas}
        setCampaigns={catalog.setCampaigns}
        notes={catalog.notes}
        bundle={bundle}
        activeWorld={catalog.activeWorld}
        setActiveWorld={catalog.setActiveWorld}
        activeCharacter={catalog.activeCharacter}
        setActiveCharacter={catalog.setActiveCharacter}
        activePersona={catalog.activePersona}
        setActivePersona={catalog.setActivePersona}
        campaignWorld={campaignWorld}
        setCampaignWorld={setCampaignWorld}
        campaignCharacter={campaignCharacter}
        setCampaignCharacter={setCampaignCharacter}
        inspectingCharacter={catalog.inspectingCharacter}
        setInspectingCharacter={catalog.setInspectingCharacter}
        inspectingWorld={catalog.inspectingWorld}
        setInspectingWorld={catalog.setInspectingWorld}
        noteContextTags={catalog.noteContextTags}
        deleteTarget={catalog.deleteTarget}
        setDeleteTarget={catalog.setDeleteTarget}
        isDeleting={catalog.isDeleting}
        handleConfirmDelete={catalog.handleConfirmDelete}
        showCharWizard={catalog.showCharWizard}
        setShowCharWizard={catalog.setShowCharWizard}
        wizardInitialDraft={catalog.wizardInitialDraft}
        setWizardInitialDraft={catalog.setWizardInitialDraft}
        wizardInitialPreassignedId={catalog.wizardInitialPreassignedId}
        setWizardInitialPreassignedId={catalog.setWizardInitialPreassignedId}
        wizardInitialWorldDraft={catalog.wizardInitialWorldDraft}
        setWizardInitialWorldDraft={catalog.setWizardInitialWorldDraft}
        wizardInitialMediaWarning={catalog.wizardInitialMediaWarning}
        setWizardInitialMediaWarning={catalog.setWizardInitialMediaWarning}
        showWorldWizard={catalog.showWorldWizard}
        setShowWorldWizard={catalog.setShowWorldWizard}
        showProfileModal={auth.showProfileModal}
        setShowProfileModal={auth.setShowProfileModal}
        profileInitialTab={auth.profileInitialTab}
        profileInitialSubTab={auth.profileInitialSubTab}
        setProfileInitialSubTab={auth.setProfileInitialSubTab}
        profileInitialOpenWizard={auth.profileInitialOpenWizard}
        setProfileInitialOpenWizard={auth.setProfileInitialOpenWizard}
        setProfileModels={auth.setProfileModels}
        showAdminModal={auth.showAdminModal}
        setShowAdminModal={auth.setShowAdminModal}
        adminInitialTab={auth.adminInitialTab}
        setAdminInitialTab={auth.setAdminInitialTab}
        adminInitialOpenWizard={auth.adminInitialOpenWizard}
        setAdminInitialOpenWizard={auth.setAdminInitialOpenWizard}
        inactiveUserPurgeDays={auth.inactiveUserPurgeDays}
        appSettings={auth.appSettings}
        setAppSettings={auth.setAppSettings}
        onMessagesUpdated={async () => {
          await Promise.all([
            auth.refreshAuthStatus(),
            auth.refreshHomeMessages(),
          ]);
        }}
        showNotesModal={catalog.showNotesModal}
        setShowNotesModal={catalog.setShowNotesModal}
        notesModalInitialId={catalog.notesModalInitialId}
        setNotesModalInitialId={catalog.setNotesModalInitialId}
        showPersonaModal={catalog.showPersonaModal}
        setShowPersonaModal={catalog.setShowPersonaModal}
        editingPersona={catalog.editingPersona}
        setEditingPersona={catalog.setEditingPersona}
        showNewCampaignModal={catalog.showNewCampaignModal}
        setShowNewCampaignModal={catalog.setShowNewCampaignModal}
        newCampaignInitialWorldId={catalog.newCampaignInitialWorldId}
        setNewCampaignInitialWorldId={catalog.setNewCampaignInitialWorldId}
        handleSaveNote={catalog.handleSaveNote}
        handleDeleteNote={catalog.handleDeleteNote}
        handleToggleNoteStar={catalog.handleToggleNoteStar}
        handleSetDefaultPersona={catalog.handleSetDefaultPersona}
        onLaunchCampaign={auth.launchCreatedCampaign}
        handleAccountDeleted={auth.handleAccountDeleted}
        refreshAuthStatus={auth.refreshAuthStatus}
        loadWorkspaceData={auth.loadWorkspaceData}
        seedUpdateTarget={catalog.seedUpdateTarget}
        setSeedUpdateTarget={catalog.setSeedUpdateTarget}
        seedUpdateBusy={catalog.seedUpdateBusy}
        seedUpdateError={catalog.seedUpdateError}
        seedUpdateRevision={catalog.seedUpdateRevision}
        onConfirmSeedUpdate={catalog.handleConfirmSeedUpdate}
        onDismissSeedUpdate={catalog.handleDismissSeedUpdate}
        workspaceGm={workspaceGm}
        modalSync={modalSync}
        onOpenProviders={onOpenProviders}
        onOpenGuidedSetup={onOpenGuidedSetup}
      />

      <NavigationGuardModal
        prompt={nav.guardPrompt}
        onConfirm={nav.confirmGuard}
        onCancel={nav.cancelGuard}
      />

      <PwaUpdateBanner
        visible={pwa.needRefresh}
        isStreaming={turnActions.isStreaming}
        isUpdating={pwa.isUpdating}
        onReload={pwa.applyUpdate}
        onDismiss={pwa.dismissUpdate}
      />
    </>
  );
};
