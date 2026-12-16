import React, { useMemo } from "react";
import { AlertCircle } from "lucide-react";
import type { WorldTab } from "../../types/appShell";
import { buildCampaignScheduleCopySources } from "../../utils/scheduleImportHelpers";
import { resolveActorBypassBlockedLinks } from "../../utils/actorIdentity";
import { DEPRECATED_WORLD_KEYS } from "../../utils/unsupportedFields";
import { UnsupportedFieldsTab } from "../shared/UnsupportedFieldsTab";
import { WorldCodexTab } from "./WorldCodexTab";
import { WorldCastTab } from "./WorldCastTab";
import { WorldMediaTab } from "./WorldMediaTab";
import { useWorldInspectorState } from "./inspector/useWorldInspectorState";
import {
  WorldInspectorBaseTab,
  WorldInspectorMapTab,
} from "./inspector/WorldInspectorBaseAndMapTabs";
import {
  WorldInspectorFooter,
  WorldInspectorHeaderAndTabs,
} from "./inspector/WorldInspectorChrome";
import { WorldInspectorSettingsTab } from "./inspector/WorldInspectorSettingsTab";
import { WorldSheetDirtyProvider } from "./inspector/WorldSheetDirtyContext";
import {
  WorldInspectorSubModals,
  renderWorldUnsupportedActions,
} from "./inspector/WorldInspectorSubModals";
import type { WorldInspectorModalProps } from "./inspector/worldInspectorActions";

export type { WorldInspectorModalProps, WorldTab };

export const WorldInspectorModal: React.FC<WorldInspectorModalProps> = (props) => {
  const {
    world, mode = "inspector", campaignWorldSettings,
    onSaveCampaignLocationLore, onSaveCampaignContainerLore,
    onToggleCampaignLoreReveal, onToggleCampaignEdgeReveal,
    onSaveCampaignLocationProps, onToggleCampaignPropReveal,
    onTransferCampaignProp, onSaveCampaignMap,
    revealedLoreIds = [], revealedEdgeIds = [], revealedPropIds = [], visitedLocationIds = [],
    metCharacterIds, activePovActorId = null, personaCharacterId = null,
    parties = [], characterStates = {}, characterRecords = {}, worldTimestamp = null,
    isMutatingLocked = false, onBackToSeed, activePersona, activePersonaTurnState, activePovTurnState,
    campaignId, isSlimBundle = false, campaignCharacters = [], activeLocationId,
    visitedContainerIds = [], appSettings = null, isAdmin = false, activeBranchTurns = [],
    onToggleItemEquip, onMutatePersonaItem, onUpdateCampaignMemories,
    onOverrideCharacterLocation, onOverrideCharacterPhysicalState,
    onOverrideCharacterObjective, onOverridePlayerPhysicalState,
    onRequestSeedUpdate, campaignPrimaryCharacterId, leafTurn,
    onOpenAddCharacterModal, onRemoveLeafAddedCharacter,
    onPatchCharacterMovementPlan, onSuggestMovementPlan, onOpenPartyModal,
    onSaveWorldToLibrary, onReturnToStoryMajorEvents, workspaceGmTrigger,
    renderBundledCharWorkspaceGmTrigger, onRestoreWorldWorkspaceGmContext,
    onRemapBundledCharWorkspaceGmContext, onBundledCharModalStateChange,
    worldCastSyncRevision = 0, bundledCastSyncRevision = 0, lastBundledCharacterSync = null,
    edgeBlockOverrides, onUpdateEdgeBranchLock, onUpdatePlayerAccess,
    isUpdatingAccess, accessActionError,
  } = props;

  const s = useWorldInspectorState(props);
  const scheduleParticipants = useMemo(
    () => Object.values(characterRecords),
    [characterRecords]
  );
  const scheduleCopySources = useMemo(
    () =>
      s.isCampaignMode
        ? buildCampaignScheduleCopySources({
            characterRecords,
            characterStates,
            campaignCharacterEntries: campaignCharacters,
            parties,
            povContext: {
              active_pov_actor_id: activePovActorId,
              persona_character_id: personaCharacterId,
            },
          })
        : [],
    [s.isCampaignMode, characterRecords, characterStates, campaignCharacters, parties, activePovActorId, personaCharacterId]
  );

  return (
    <WorldSheetDirtyProvider store={s.dirtyRegistry}>
      <div
        className="modal-backdrop"
        onClick={mode === "wizard" ? undefined : s.requestClose}
      >
      <div
        ref={s.dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={s.titleId}
        tabIndex={-1}
        className="modal-panel modal-panel--sheet-wide"
        onClick={(e) => e.stopPropagation()}
      >
        <WorldInspectorHeaderAndTabs
          titleId={s.titleId}
          mode={mode}
          isCampaignMode={s.isCampaignMode}
          campaignUnlockLore={s.campaignUnlockLore}
          world={world}
          activeTab={s.activeTab}
          mediaImageCount={s.media.filter((m) => m.media_type === "image").length}
          bundledCastCount={s.bundledCastCount}
          locationCount={s.effectiveLocations.length}
          invalidLocationLoreCount={s.invalidLocationLoreCount}
          loreCount={s.effectiveLoreNodes.length}
          invalidWorldLoreCount={s.invalidWorldLoreCount}
          unsupportedKeysCount={s.unsupportedKeysCount}
          stagedUnsupportedDeletesCount={s.stagedUnsupportedDeletes.size}
          onSelectTab={s.handleSelectTab}
          onRequestClose={s.requestClose}
          onRequestSeedUpdate={onRequestSeedUpdate}
          workspaceGmTrigger={mode === "inspector" ? workspaceGmTrigger : undefined}
        />

        <div className="modal-body">
          <WorldInspectorBaseTab
            activeTab={s.activeTab}
            mode={mode}
            isCampaignMode={s.isCampaignMode}
            name={s.name}
            globalRules={s.globalRules}
            onChangeName={s.setName}
            onChangeGlobalRules={s.setGlobalRules}
            onMarkDirty={s.markDirty}
          />

          <WorldMediaTab
            isActive={s.activeTab === "media"}
            mode={mode}
            worldId={s.activeWorldId}
            media={s.media}
            containers={s.effectiveContainers}
            locations={s.effectiveLocations}
            isDirty={s.isDirty}
            appSettings={appSettings}
            isAdmin={isAdmin}
            onWorldMutated={s.handleWorldMediaMutated}
          />
          {!s.isCampaignMode && mode === "inspector" && (
            <WorldCastTab
              isActive={s.activeTab === "cast"}
              mode={mode}
              world={{
                ...world,
                id: s.activeWorldId,
                name: s.name,
                global_rules: s.globalRules,
                containers: s.effectiveContainers,
                locations: s.effectiveLocations,
                edges: s.effectiveEdges,
                lore_nodes: s.effectiveLoreNodes,
                media: s.media,
                bundled_cast_count: s.bundledCastCount,
              }}
              isDirty={s.isDirty}
              appSettings={appSettings}
              isAdmin={isAdmin}
              onWorldMutated={s.handleWorldMediaMutated}
              renderBundledCharWorkspaceGmTrigger={renderBundledCharWorkspaceGmTrigger}
              onRestoreWorldWorkspaceGmContext={onRestoreWorldWorkspaceGmContext}
              onRemapBundledCharWorkspaceGmContext={onRemapBundledCharWorkspaceGmContext}
              onBundledCharModalStateChange={onBundledCharModalStateChange}
              worldCastSyncRevision={worldCastSyncRevision}
              bundledCastSyncRevision={bundledCastSyncRevision}
              lastBundledCharacterSync={lastBundledCharacterSync}
            />
          )}

          <WorldInspectorMapTab
            activeTab={s.activeTab}
            mode={mode}
            isCampaignMode={s.isCampaignMode}
            worldId={world.id}
            activeWorldId={s.activeWorldId}
            name={s.name}
            globalRules={s.globalRules}
            effectiveContainers={s.effectiveContainers}
            effectiveLocations={s.effectiveLocations}
            effectiveEdges={s.effectiveEdges}
            activeLocationId={activeLocationId}
            campaignUnlockLore={s.campaignUnlockLore}
            isMutatingLocked={isMutatingLocked}
            revealedLoreIds={revealedLoreIds}
            revealedEdgeIds={revealedEdgeIds}
            revealedPropIds={revealedPropIds}
            parties={parties}
            characterStates={characterStates}
            characterRecords={characterRecords}
            worldTimestamp={worldTimestamp}
            loreNodes={s.loreNodes}
            activePersona={activePersona}
            campaignCharacters={campaignCharacters}
            visitedContainerIds={visitedContainerIds}
            media={s.media}
            defaultStartingCharsByLocationId={props.defaultStartingCharsByLocationId}
            externalMapFocus={s.externalMapFocus}
            mapReturnLabel={s.mapReturnContext?.label ?? null}
            onReturnToCodex={s.handleReturnToCodex}
            isDirty={s.isDirty}
            saving={s.saving}
            onCreateStarterLocation={(loc) => {
              s.setLocations([loc]);
              s.markDirty();
            }}
            onOpenReimagine={() => s.setShowReimagineModal(true)}
            onSaveCampaignMap={onSaveCampaignMap}
            onSaveMapEditor={(closeAfter) => s.handleSave({ closeAfter })}
            onRequestClose={s.requestClose}
            onChangeGraph={({ containers: c, locations: l, edges: e }) => {
              s.setContainers(c);
              s.setLocations(l);
              s.setEdges(e);
              s.markDirty();
            }}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleCampaignLoreReveal={onToggleCampaignLoreReveal}
            onToggleCampaignEdgeReveal={onToggleCampaignEdgeReveal}
            onSaveCampaignLocationProps={onSaveCampaignLocationProps}
            onToggleCampaignPropReveal={onToggleCampaignPropReveal}
            onTransferCampaignProp={onTransferCampaignProp}
            onOpenInternalMechanicsHelp={s.handleOpenInternalMechanicsHelp}
            onSaveWorldToLibrary={onSaveWorldToLibrary}
            edgeBlockOverrides={edgeBlockOverrides}
            activePersonaTurnState={activePovTurnState ?? activePersonaTurnState}
            activePovActorId={activePovActorId}
            onUpdateEdgeBranchLock={onUpdateEdgeBranchLock}
          />

          <WorldCodexTab
            worldId={s.activeWorldId}
            isActive={s.activeTab === "codex"}
            isCampaignMode={s.isCampaignMode}
            unlockLore={s.isCampaignMode ? s.campaignUnlockLore : false}
            revealedLoreIds={revealedLoreIds}
            isMutatingLocked={isMutatingLocked}
            campaignId={campaignId}
            loreNodes={s.effectiveLoreNodes}
            pendingWorldLoreTagDrafts={s.pendingWorldLoreTagDrafts}
            containers={s.effectiveContainers}
            locations={s.effectiveLocations}
            visitedContainerIds={visitedContainerIds}
            activeLocationId={activeLocationId}
            activeWorldName={s.name}
            worldContext={{
              worldId: s.activeWorldId,
              worldName: s.name,
              genre: s.globalRules.genre,
              tone: s.globalRules.tone,
              settingOverview: s.globalRules.setting_overview,
            }}
            activePersona={activePersona}
            activePersonaTurnState={activePersonaTurnState}
            isSlimBundle={isSlimBundle}
            campaignCharacters={campaignCharacters}
            metCharacterIds={metCharacterIds}
            activeParties={parties}
            activePovActorId={activePovActorId}
            personaCharacterId={personaCharacterId}
            characterRecords={characterRecords}
            characterStates={characterStates}
            characterNameMap={s.characterNameMap}
            activeBranchTurns={activeBranchTurns}
            externalFocusRequest={s.codexFocusRequest}
            onReturnToWorldTab={(tab) => s.handleSelectTab(tab)}
            onReturnToStoryMajorEvents={onReturnToStoryMajorEvents}
            onItemAction={onToggleItemEquip}
            onPersonaItemAction={onMutatePersonaItem}
            onSaveMemories={onUpdateCampaignMemories}
            onRelocateCharacter={onOverrideCharacterLocation}
            onOverrideCharacterPhysicalState={onOverrideCharacterPhysicalState}
            onOverrideCharacterObjective={onOverrideCharacterObjective}
            onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
            campaignPrimaryCharacterId={campaignPrimaryCharacterId}
            leafTurn={leafTurn}
            onOpenAddCharacterModal={onOpenAddCharacterModal}
            onRemoveLeafAddedCharacter={onRemoveLeafAddedCharacter}
            scheduleContext={
              s.isCampaignMode
                ? {
                    containers: s.effectiveContainers,
                    edges: s.effectiveEdges,
                    revealedEdgeIds: [...revealedEdgeIds],
                    visitedLocationIds: [...visitedLocationIds],
                    parties,
                    participants: scheduleParticipants,
                    personaName: activePersona?.name ?? null,
                    worldTimestamp,
                    activeLocationId,
                    copySources: scheduleCopySources,
                    onPatchCharacterMovementPlan,
                    onSuggestMovementPlan,
                    onOpenPartyModal,
                    edgeBlockOverrides,
                    playerBypassBlockedLinks: resolveActorBypassBlockedLinks({
                      characterStates,
                      activePovActorId,
                      personaTurnState: activePovTurnState ?? activePersonaTurnState,
                    }),
                    onUpdatePlayerAccess,
                    isUpdatingAccess,
                    accessActionError,
                  }
                : undefined
            }
            onUpdateLoreNodes={(updater) => {
              s.setLoreNodes(updater);
              if (s.isCampaignMode) s.setCampaignWorldLoreDirty(true);
            }}
            onUpdatePendingTagDrafts={(updater) => s.setPendingWorldLoreTagDrafts(updater)}
            onMarkDirty={s.markDirty}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleLoreReveal={onToggleCampaignLoreReveal}
            onOpenOnMap={s.handleOpenOnMapFromCodex}
            onFocusCharacterOnMap={s.handleFocusCharacterOnMapFromCodex}
          />

          <WorldInspectorSettingsTab
            activeTab={s.activeTab}
            isCampaignMode={s.isCampaignMode}
            isMutatingLocked={isMutatingLocked}
            savingGmToggle={s.savingGmToggle}
            globalRules={s.globalRules}
            campaignWorldSettings={campaignWorldSettings}
            campaignDescribeFirstVisit={s.campaignDescribeFirstVisit}
            campaignAutoSpawnOnSearchCrit={s.campaignAutoSpawnOnSearchCrit}
            campaignAutoExtractPartyRoutines={s.campaignAutoExtractPartyRoutines}
            campaignAutoExtractAppointments={s.campaignAutoExtractAppointments}
            campaignRemoteCommsEnabled={s.campaignRemoteCommsEnabled}
            campaignRemoteCommsMedium={s.campaignRemoteCommsMedium}
            campaignUnlockLore={s.campaignUnlockLore}
            onChangeCampaignDescribeFirstVisit={s.setCampaignDescribeFirstVisit}
            onChangeCampaignAutoSpawnOnSearchCrit={s.setCampaignAutoSpawnOnSearchCrit}
            onChangeCampaignAutoExtractPartyRoutines={
              s.setCampaignAutoExtractPartyRoutines
            }
            onChangeCampaignAutoExtractAppointments={
              s.setCampaignAutoExtractAppointments
            }
            onChangeCampaignRemoteCommsEnabled={s.setCampaignRemoteCommsEnabled}
            onChangeCampaignRemoteCommsMedium={s.setCampaignRemoteCommsMedium}
            onChangeGlobalRules={s.setGlobalRules}
            onToggleUnlockLore={s.handleToggleUnlockLore}
            onMarkDirty={s.markDirty}
            onOpenInternalMechanicsHelp={s.handleOpenInternalMechanicsHelp}
          />

          {s.unsupportedKeysCount > 0 && (
            <UnsupportedFieldsTab
              isActive={s.activeTab === "unsupported"}
              unsupportedFields={s.unsupportedFields}
              stagedDeletes={s.stagedUnsupportedDeletes}
              readOnly={s.isCampaignMode || isMutatingLocked}
              accentColor="cyan"
              deprecatedKeys={DEPRECATED_WORLD_KEYS}
              saveActionLabel="Save Changes"
              onStageDelete={s.handleStageUnsupportedDelete}
              onUndoDelete={s.handleUndoUnsupportedDelete}
              renderFieldActions={(key, value) =>
                renderWorldUnsupportedActions({
                  key,
                  value,
                  globalRules: s.globalRules,
                  onMigrateWorldRuleText: s.handleMigrateWorldRuleText,
                })
              }
            />
          )}

          {s.error && (
            <div
              style={{
                color: "#fda4af",
                background: "rgba(244, 63, 94, 0.1)",
                border: "1px solid rgba(244, 63, 94, 0.35)",
                borderRadius: 6,
                padding: "8px 12px",
                fontSize: "0.78rem",
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <AlertCircle size={15} />
              <span>{s.error}</span>
            </div>
          )}
        </div>

        <WorldInspectorFooter
          mode={mode}
          isCampaignMode={s.isCampaignMode}
          isDirty={s.isDirty}
          effectiveIsDirty={s.effectiveIsDirty}
          hasSubEditorDirty={s.dirtySnapshot.hasAnyDirty}
          justSaved={s.justSaved}
          saving={s.saving}
          exportingWorld={s.exportingWorld}
          locationsCount={s.locations.length}
          mapHasBlockingErrors={s.mapHasBlockingErrors}
          isMutatingLocked={isMutatingLocked}
          activeTab={s.activeTab}
          onBackToSeed={onBackToSeed}
          onRequestClose={s.requestClose}
          onOpenExport={() => s.setShowExportDialog(true)}
          onSave={(closeAfter) => s.handleSave({ closeAfter })}
        />
      </div>

      <WorldInspectorSubModals
        showExportDialog={s.showExportDialog}
        exportingWorld={s.exportingWorld}
        exportIncludeChars={s.exportIncludeChars}
        exportIncludeMedia={s.exportIncludeMedia}
        onCloseExport={() => s.setShowExportDialog(false)}
        onChangeExportIncludeChars={s.setExportIncludeChars}
        onChangeExportIncludeMedia={s.setExportIncludeMedia}
        onExecuteExport={() => void s.handleExportWorld()}
        showReimagineModal={s.showReimagineModal}
        reimagining={s.reimagining}
        reimagineError={s.reimagineError}
        reimagineDescription={s.reimagineDescription}
        reimagineCount={s.reimagineCount}
        locationsWithLoreCount={s.locationsWithLoreCount}
        worldName={s.name}
        worldGenre={s.globalRules.genre}
        onCloseReimagine={() => s.setShowReimagineModal(false)}
        onChangeReimagineDescription={s.setReimagineDescription}
        onChangeReimagineCount={s.setReimagineCount}
        onExecuteReimagine={() => void s.handleExecuteReimagine()}
      />
      </div>
    </WorldSheetDirtyProvider>
  );
};
