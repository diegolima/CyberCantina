import React from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpCircle,
  BookOpen,
  Check,
  Compass,
  Globe,
  Image as ImageIcon,
  SlidersHorizontal,
  Upload,
  X,
} from "lucide-react";
import type { WorldTab } from "../../types/appShell";
import { DEPRECATED_WORLD_KEYS } from "../../utils/unsupportedFields";
import { SplitSaveButton } from "../shared/SplitSaveButton";
import { UnsupportedFieldsTab } from "../shared/UnsupportedFieldsTab";
import { WorldCodexTab } from "./WorldCodexTab";
import { WorldMediaTab } from "./WorldMediaTab";
import { useWorldInspectorState } from "./inspector/useWorldInspectorState";
import {
  WorldInspectorBaseTab,
  WorldInspectorMapTab,
} from "./inspector/WorldInspectorBaseAndMapTabs";
import { WorldInspectorSettingsTab } from "./inspector/WorldInspectorSettingsTab";
import {
  WorldInspectorSubModals,
  renderWorldUnsupportedActions,
} from "./inspector/WorldInspectorSubModals";
import type { WorldInspectorModalProps } from "./inspector/worldInspectorActions";

export type { WorldInspectorModalProps, WorldTab };

export const WorldInspectorModal: React.FC<WorldInspectorModalProps> = (props) => {
  const {
    world,
    mode = "inspector",
    campaignWorldSettings,
    onSaveCampaignLocationLore,
    onSaveCampaignContainerLore,
    onToggleCampaignLoreReveal,
    onToggleCampaignEdgeReveal,
    onSaveCampaignLocationProps,
    onToggleCampaignPropReveal,
    onTransferCampaignProp,
    onSaveCampaignMap,
    revealedLoreIds = [],
    revealedEdgeIds = [],
    revealedPropIds = [],
    parties = [],
    characterStates = {},
    characterRecords = {},
    worldTimestamp = null,
    isMutatingLocked = false,
    onBackToSeed,
    activePersona,
    activePersonaTurnState,
    campaignId,
    campaignCharacters = [],
    activeLocationId,
    visitedContainerIds = [],
    appSettings = null,
    isAdmin = false,
    activeBranchTurns = [],
    onToggleItemEquip,
    onUpdateCampaignMemories,
    onOverrideCharacterLocation,
    onOverrideCharacterPhysicalState,
    onOverrideCharacterObjective,
    onOverridePlayerPhysicalState,
    onRequestSeedUpdate,
    campaignPrimaryCharacterId,
    leafTurn,
    onOpenAddCharacterModal,
    onRemoveLeafAddedCharacter,
  } = props;

  const s = useWorldInspectorState(props);

  return (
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
        <div className="modal-header">
          <span id={s.titleId} style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Globe size={18} color="var(--accent-cyan)" />
            World Sheet
            {s.isCampaignMode && s.campaignUnlockLore && (
              <span
                style={{
                  fontSize: "0.7rem",
                  color: "var(--accent-amber)",
                  background: "rgba(245, 158, 11, 0.14)",
                  border: "1px solid rgba(245, 158, 11, 0.45)",
                  padding: "2px 8px",
                  borderRadius: 999,
                  fontWeight: 600,
                }}
              >
                GM Mode Active
              </span>
            )}
            {mode === "wizard" && (
              <span
                style={{
                  fontSize: "0.72rem",
                  color: "var(--accent-cyan)",
                  background: "rgba(34, 211, 238, 0.1)",
                  border: "1px solid rgba(34, 211, 238, 0.3)",
                  padding: "2px 8px",
                  borderRadius: 999,
                  fontWeight: 500,
                }}
              >
                1.2 Wizard Draft
              </span>
            )}
          </span>
          <button
            type="button"
            className="btn"
            onClick={s.requestClose}
            aria-label="Close modal"
          >
            <X size={15} />
          </button>
        </div>

        {!s.isCampaignMode &&
          mode === "inspector" &&
          world?.seed_update?.update_available &&
          onRequestSeedUpdate && (
            <div
              className={`seed-update-banner ${
                world.seed_update.is_dismissed ? "is-skipped" : "is-cyan"
              }`}
              role="region"
              aria-label="World seed update"
            >
              <div className="seed-update-banner-main">
                <ArrowUpCircle
                  size={15}
                  color={
                    world.seed_update.is_dismissed
                      ? "var(--text-muted)"
                      : "var(--accent-cyan)"
                  }
                />
                {world.seed_update.is_dismissed ? (
                  <span>
                    Built-in seed v{world.seed_update.latest_version} available (skipped)
                  </span>
                ) : (
                  <span>
                    <strong>
                      Update available (v{world.seed_update.current_version} → v
                      {world.seed_update.latest_version})
                    </strong>
                    {world.seed_update.changelog
                      ? ` — ${world.seed_update.changelog}`
                      : ""}
                  </span>
                )}
              </div>
              <button
                type="button"
                className={`btn btn-sm ${
                  world.seed_update.is_dismissed ? "" : "seed-update-cyan-btn"
                }`}
                onClick={() => onRequestSeedUpdate(world)}
              >
                {world.seed_update.is_dismissed ? "Review Update" : "Update"}
              </button>
            </div>
          )}

        <div className="modal-tabs modal-tabs-cyan" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={s.activeTab === "base"}
            className={`modal-tab-btn ${s.activeTab === "base" ? "active" : ""}`}
            onClick={() => s.setActiveTab("base")}
          >
            <Globe size={14} />
            <span>Base</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={s.activeTab === "media"}
            className={`modal-tab-btn ${s.activeTab === "media" ? "active" : ""}`}
            onClick={() => s.setActiveTab("media")}
          >
            <ImageIcon size={14} />
            <span>Media</span>
            <span className="modal-tab-badge">
              {s.media.filter((m) => m.media_type === "image").length}
            </span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={s.activeTab === "map"}
            className={`modal-tab-btn ${s.activeTab === "map" ? "active" : ""}`}
            onClick={() => s.setActiveTab("map")}
          >
            <Compass size={14} />
            <span>Map</span>
            <span className="modal-tab-badge">{s.effectiveLocations.length}</span>
            {s.invalidLocationLoreCount > 0 && (
              <span
                className="modal-tab-badge"
                style={{
                  background: "rgba(244, 63, 94, 0.22)",
                  color: "#fda4af",
                  border: "1px solid rgba(244, 63, 94, 0.5)",
                }}
                title={`${s.invalidLocationLoreCount} incomplete location lore entry/entries`}
              >
                !{s.invalidLocationLoreCount}
              </span>
            )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={s.activeTab === "codex"}
            className={`modal-tab-btn ${s.activeTab === "codex" ? "active" : ""}`}
            onClick={() => s.setActiveTab("codex")}
          >
            <BookOpen size={14} />
            <span>Codex</span>
            <span className="modal-tab-badge">{s.effectiveLoreNodes.length}</span>
            {s.invalidWorldLoreCount > 0 &&
              (!s.isCampaignMode || s.campaignUnlockLore) && (
                <span
                  className="modal-tab-badge"
                  style={{
                    background: "rgba(244, 63, 94, 0.22)",
                    color: "#fda4af",
                    border: "1px solid rgba(244, 63, 94, 0.5)",
                  }}
                  title={`${s.invalidWorldLoreCount} incomplete Codex lore entry/entries`}
                >
                  !{s.invalidWorldLoreCount}
                </span>
              )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={s.activeTab === "settings"}
            className={`modal-tab-btn ${s.activeTab === "settings" ? "active" : ""}`}
            onClick={() => s.setActiveTab("settings")}
          >
            <SlidersHorizontal size={14} />
            <span>World Settings</span>
          </button>
          {s.unsupportedKeysCount > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={s.activeTab === "unsupported"}
              className={`modal-tab-btn ${
                s.activeTab === "unsupported" ? "active" : ""
              }`}
              onClick={() => s.setActiveTab("unsupported")}
            >
              <AlertTriangle size={14} />
              <span>Unsupported</span>
              <span className="modal-tab-badge">
                {Math.max(
                  0,
                  s.unsupportedKeysCount - s.stagedUnsupportedDeletes.size
                )}
              </span>
            </button>
          )}
        </div>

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
            externalMapFocus={s.externalMapFocus}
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
            campaignCharacters={campaignCharacters}
            characterNameMap={s.characterNameMap}
            activeBranchTurns={activeBranchTurns}
            externalFocusRequest={s.codexFocusRequest}
            onReturnToWorldTab={(tab) => s.setActiveTab(tab)}
            onItemAction={onToggleItemEquip}
            onSaveMemories={onUpdateCampaignMemories}
            onRelocateCharacter={onOverrideCharacterLocation}
            onOverrideCharacterPhysicalState={onOverrideCharacterPhysicalState}
            onOverrideCharacterObjective={onOverrideCharacterObjective}
            onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
            campaignPrimaryCharacterId={campaignPrimaryCharacterId}
            leafTurn={leafTurn}
            onOpenAddCharacterModal={onOpenAddCharacterModal}
            onRemoveLeafAddedCharacter={onRemoveLeafAddedCharacter}
            onUpdateLoreNodes={(updater) => {
              s.setLoreNodes(updater);
              if (s.isCampaignMode) s.setCampaignWorldLoreDirty(true);
            }}
            onUpdatePendingTagDrafts={(updater) => s.setPendingWorldLoreTagDrafts(updater)}
            onMarkDirty={s.markDirty}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleLoreReveal={onToggleCampaignLoreReveal}
            onOpenOnMap={(kind, id) => {
              s.setExternalMapFocus({
                kind,
                id,
                nonce: ++s.focusNonceRef.current,
              });
              s.setActiveTab("map");
            }}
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
            campaignUnlockLore={s.campaignUnlockLore}
            onChangeCampaignDescribeFirstVisit={s.setCampaignDescribeFirstVisit}
            onChangeCampaignAutoSpawnOnSearchCrit={s.setCampaignAutoSpawnOnSearchCrit}
            onChangeCampaignAutoExtractPartyRoutines={
              s.setCampaignAutoExtractPartyRoutines
            }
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

        <div
          className={`modal-footer${
            s.isCampaignMode && !s.isDirty && s.activeTab === "codex"
              ? " modal-footer--hide-mobile-readonly"
              : ""
          }`}
        >
          {mode === "wizard" ? (
            <>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                {onBackToSeed && (
                  <button
                    type="button"
                    className="btn"
                    disabled={s.saving}
                    onClick={onBackToSeed}
                  >
                    ← Back to Seed
                  </button>
                )}
                <span style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
                  {s.isDirty
                    ? "Draft customized. Ready to commit world & spatial graph."
                    : "Click any field above or switch tabs to customize before committing."}
                </span>
              </div>
              <div style={{ display: "flex", gap: 10 }}>
                <button
                  type="button"
                  className="btn"
                  disabled={s.saving}
                  onClick={s.requestClose}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-cyan"
                  disabled={s.saving || s.locations.length === 0 || s.mapHasBlockingErrors}
                  onClick={() => {
                    void s.handleSave({ closeAfter: true });
                  }}
                >
                  <Check size={15} />
                  {s.saving ? "Saving..." : "Commit World & Spatial Graph"}
                </button>
              </div>
            </>
          ) : (
            <>
              <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
                {s.isCampaignMode
                  ? s.effectiveIsDirty
                    ? "Unsaved campaign setting change ready. Applies from future turns only."
                    : s.justSaved
                    ? "Changes saved."
                    : "Adjust World Settings to customize this campaign independently."
                  : s.mapHasBlockingErrors
                  ? "Resolve unlinked locations or hierarchy errors on the Map tab before saving."
                  : s.isDirty
                  ? "Unsaved edits ready. Saving preserves existing campaigns via silent versioning."
                  : s.justSaved
                  ? "Changes saved."
                  : "Click any field above to edit."}
              </div>
              <div style={{ display: "flex", gap: 10 }}>
                {!s.isCampaignMode && (
                  <button
                    type="button"
                    className="btn"
                    disabled={s.exportingWorld}
                    onClick={() => s.setShowExportDialog(true)}
                    title="Export this world as a .zcc package"
                    style={{ display: "flex", alignItems: "center", gap: 6 }}
                  >
                    <Upload size={14} color="var(--accent-cyan)" />
                    {s.exportingWorld ? "Exporting..." : "Export (.zcc)"}
                  </button>
                )}
                <button type="button" className="btn" onClick={s.requestClose}>
                  {s.effectiveIsDirty ? "Cancel" : "Close"}
                </button>
                {s.effectiveIsDirty && (
                  <SplitSaveButton
                    variantClass="btn-amber"
                    disabled={
                      s.saving ||
                      (!s.isCampaignMode && s.mapHasBlockingErrors) ||
                      (s.isCampaignMode && isMutatingLocked)
                    }
                    menuDirection="up"
                    menuAlign="right"
                    testId="world-modal-save-btn"
                    onSave={() => s.handleSave({ closeAfter: false })}
                    onSaveAndClose={() => s.handleSave({ closeAfter: true })}
                    label={
                      <>
                        <Check size={14} />
                        {s.saving ? "Saving..." : "Save Changes"}
                      </>
                    }
                  />
                )}
              </div>
            </>
          )}
        </div>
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
  );
};
