import React from "react";
import { ArrowLeft, BookOpen, Plus, Search, UserPlus, X } from "lucide-react";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import type { MechanicsSubcategoryId } from "../../types";
import type { CodexFocusRequest } from "../../types/appShell";
import { ImageLightboxModal } from "../shared/ImageLightboxModal";
import { NavigationGuardModal } from "../shared/NavigationGuardModal";
import { CodexDetailPane } from "./codex/CodexDetailPane";
import { CodexHubView } from "./codex/CodexHubView";
import { CodexMasterPane } from "./codex/CodexMasterPane";
import { CodexMobileTopicsSheet } from "./codex/CodexMobileTopicsSheet";
import { CODEX_SCHEDULE_LEAVE_GUARD_PROMPT } from "./codex/codexLeaveGuard";
import { useWorldCodexState } from "./codex/useWorldCodexState";
import type { WorldCodexTabProps } from "./codex/useWorldCodexData";
import { isEditableCodexSection } from "./codexHelpers";

export type { CodexFocusRequest, WorldCodexTabProps };

export const WorldCodexTab: React.FC<WorldCodexTabProps> = (props) => {
  const {
    worldId,
    isActive,
    isCampaignMode,
    unlockLore = false,
    revealedLoreIds = [],
    isMutatingLocked = false,
    campaignId,
    isSlimBundle = false,
    loreNodes,
    pendingWorldLoreTagDrafts,
    containers,
    locations,
    visitedContainerIds = [],
    activeLocationId,
    activeWorldName,
    worldContext,
    activePersona,
    activeBranchTurns = [],
    onUpdatePendingTagDrafts,
    onOpenOnMap,
    onFocusCharacterOnMap,
    onSaveCampaignLocationLore,
    onSaveCampaignContainerLore,
    onToggleLoreReveal,
    onItemAction,
    onPersonaItemAction,
    onSaveMemories,
    onRelocateCharacter,
    onOverrideCharacterPhysicalState,
    onOverrideCharacterObjective,
    onOverridePlayerPhysicalState,
    onOpenAddCharacterModal,
    onRemoveLeafAddedCharacter,
    scheduleContext,
  } = props;

  const s = useWorldCodexState(props);
  const { data } = s;

  useOverlayBackHandler({
    id: "codex-item-leave-guard",
    isOpen: isActive && Boolean(s.pendingCodexNav),
    priority: 25,
    onClose: s.cancelPendingCodexNav,
  });

  const toggleMechanicsSubcat = (subcatId: MechanicsSubcategoryId) => {
    s.setExpandedMechanicsSubcats((prev) => {
      const next = new Set(prev);
      if (next.has(subcatId)) next.delete(subcatId);
      else next.add(subcatId);
      return next;
    });
  };

  return (
    <div
      className="codex-root"
      style={{ display: isActive ? "flex" : "none" }}
    >
      {/* Persistent Top Bar (Single Search Input Contract) */}
      <div className="codex-topbar">
        <div className="codex-topbar-left">
          {data.isTwoPaneMode ? (
            <>
              <button type="button" className="btn btn-sm" onClick={s.handleBackToHub}>
                <ArrowLeft size={13} /> All Categories
              </button>
              {s.codexReturnTarget && (
                <button
                  type="button"
                  className="btn btn-sm btn-amber"
                  onClick={s.handleReturnFromMechanics}
                >
                  <ArrowLeft size={13} /> Return to {s.codexReturnTarget.label}
                </button>
              )}
            </>
          ) : (
            <span className="codex-topbar-heading">
              <BookOpen size={14} color="var(--accent-violet)" />
              World Codex ({loreNodes.length})
            </span>
          )}
          {data.isTwoPaneMode && (
            <span className="codex-topbar-crumb">
              {data.isGlobalSearchMode
                ? `Search Results (${data.totalGlobalSearchCount})`
                : data.activeSectionMeta?.label}
            </span>
          )}
        </div>

        <div className="codex-topbar-actions">
          {/* Global Quick Search: mounted ONLY on Hub View & Global Search 2-Pane View */}
          {s.activeSection === null && (
            <div className="ui-search-wrap ui-search-wrap--codex">
              <Search size={13} className="ui-search-icon" />
              <input
                ref={s.globalSearchInputRef}
                type="text"
                className="ui-search-input ui-search-input--panel ui-search-input--cyan"
                placeholder="Search Codex titles, keywords, or content..."
                aria-label="Search Codex titles, keywords, or content"
                value={s.globalQuery}
                onChange={(e) => s.handleGlobalQueryChange(e.target.value)}
                onKeyDown={(e) =>
                  s.handleSearchInputKeyDown(e, s.globalQuery, s.handleClearGlobalSearch)
                }
              />
              {s.globalQuery.length > 0 && (
                <button
                  type="button"
                  className="ui-search-clear"
                  aria-label="Clear search"
                  onClick={s.handleClearGlobalSearch}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          )}

          {isCampaignMode &&
            s.activeSection === "major_characters" &&
            onOpenAddCharacterModal && (
              <button
                type="button"
                className="btn btn-sm codex-add-char-btn"
                disabled={isMutatingLocked}
                onClick={onOpenAddCharacterModal}
              >
                <UserPlus size={13} /> Add Character
              </button>
            )}

          {data.canEditWorldLore &&
            (!s.activeSection || isEditableCodexSection(s.activeSection)) && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => s.handleAddLoreEntry()}
              >
                <Plus size={13} /> Add Entry
              </button>
            )}
        </div>
      </div>

      {/* Hub View OR 2-Pane Master-Detail View */}
      {!data.isTwoPaneMode ? (
        <CodexHubView
          hubSectionData={data.hubSectionData}
          canEditWorldLore={data.canEditWorldLore}
          onOpenSection={s.handleOpenSection}
          onOpenMechanicsTopic={(id) => s.handleOpenMechanicsTopic(id, null)}
        />
      ) : (
        <div
          className={`codex-two-pane ${
            s.mobilePane === "detail"
              ? "codex-two-pane--mobile-detail"
              : "codex-two-pane--mobile-list"
          }`}
        >
          <CodexMasterPane
            activeSection={s.activeSection}
            activeSectionMeta={data.activeSectionMeta}
            isCampaignMode={isCampaignMode}
            canEditWorldLore={data.canEditWorldLore}
            unlockLore={unlockLore}
            activeLocationId={activeLocationId}
            isGlobalSearchMode={data.isGlobalSearchMode}
            globalQuery={s.globalQuery}
            categoryQuery={s.categoryQuery}
            selectedEntryKey={s.selectedEntryKey}
            invalidCountsBySection={data.invalidCountsBySection}
            globalSearchHits={data.globalSearchHits}
            globalMechanicsHits={data.globalMechanicsHits}
            totalGlobalSearchCount={data.totalGlobalSearchCount}
            editableLoreItems={data.editableLoreItems}
            locationRoots={data.locationTree.roots}
            effectiveExpandedContainerIds={data.effectiveExpandedContainerIds}
            allLocationContainerIds={data.allLocationContainerIds}
            majorCharacterItems={data.majorCharacterItems}
            mechanicsRoots={data.mechanicsTree.roots}
            effectiveExpandedMechanicsSubcats={data.effectiveExpandedMechanicsSubcats}
            allMechanicsSubcategoryIds={data.allMechanicsSubcategoryIds}
            artifactUnlinkNotice={s.artifactUnlinkNotice}
            onOpenSection={s.handleOpenSection}
            onChangeCategoryQuery={(q) => {
              s.setFrozenOrderIds(null);
              s.setCategoryQuery(q);
            }}
            onClearGlobalSearch={s.handleClearGlobalSearch}
            onSearchAllFromCategory={s.handleSearchAllFromCategory}
            onSetExpandedContainerIds={s.setExpandedContainerIds}
            onSetExpandedMechanicsSubcats={s.setExpandedMechanicsSubcats}
            onSelectEntry={(key, opts) =>
              s.selectEntryForDetail(key, () => {
                if (opts?.clearCharFocus) s.setCharFocusTarget(null);
                if (opts?.clearFrozen) s.setFrozenOrderIds(null);
              })
            }
            onSearchInputKeyDown={s.handleSearchInputKeyDown}
            onListKeyDown={s.handleListKeyDown}
          />

          <CodexDetailPane
            worldId={worldId}
            campaignId={campaignId}
            isSlimBundle={isSlimBundle}
            loreNodes={loreNodes}
            isCampaignMode={isCampaignMode}
            canEditWorldLore={data.canEditWorldLore}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            isMutatingLocked={isMutatingLocked}
            activeSection={s.activeSection}
            activeSectionMeta={data.activeSectionMeta}
            isGlobalSearchMode={data.isGlobalSearchMode}
            globalQuery={s.globalQuery}
            categoryQuery={s.categoryQuery}
            selectedEntryKey={s.selectedEntryKey}
            globalSearchHits={data.globalSearchHits}
            globalMechanicsHits={data.globalMechanicsHits}
            editableLoreItems={data.editableLoreItems}
            visibleLocationFlat={data.visibleLocationFlat}
            majorCharacterItems={data.majorCharacterItems}
            activeMechanicsArticle={data.activeMechanicsArticle}
            pendingWorldLoreTagDrafts={pendingWorldLoreTagDrafts}
            containers={containers}
            locations={locations}
            visitedContainerIds={visitedContainerIds}
            activeLocationId={activeLocationId}
            activeWorldName={activeWorldName}
            worldContext={worldContext}
            activePersona={activePersona}
            effectivePersonaTurnState={data.effectivePersonaTurnState}
            resolvedCharacterNameMap={data.resolvedCharacterNameMap}
            activeBranchTurns={activeBranchTurns}
            resolvedPrimaryCharId={data.resolvedPrimaryCharId}
            effectiveLeafTurn={data.effectiveLeafTurn}
            charFocusTarget={s.charFocusTarget}
            reclassifiedNotice={s.reclassifiedNotice}
            artifactUnlinkNotice={s.artifactUnlinkNotice}
            highlightedLoreId={s.highlightedLoreId}
            mobileTopicsSheetOpen={s.mobileTopicsSheetOpen}
            titleInputRef={s.titleInputRef}
            onMobileBackToList={() => {
              s.setMobileTopicsSheetOpen(false);
              s.setMobilePane("list");
            }}
            onOpenMobileTopicsSheet={() => s.setMobileTopicsSheetOpen(true)}
            onOpenMechanicsTopic={s.handleOpenMechanicsTopic}
            onAddLoreEntry={s.handleAddLoreEntry}
            onDismissMoveNotice={() => s.setReclassifiedNotice(null)}
            onCategoryChange={s.handleCategoryChange}
            onFreezeOrder={(ids) => s.setFrozenOrderIds(ids)}
            onClearFreezeOrder={() => s.setFrozenOrderIds(null)}
            onUpdateLore={s.handleUpdateLore}
            onDraftTagsChange={(loreId, draft) =>
              onUpdatePendingTagDrafts((prev) => ({ ...prev, [loreId]: draft }))
            }
            onDuplicateLore={s.handleDuplicateLore}
            onDeleteLore={s.handleDeleteLore}
            onJumpToLoreId={s.handleJumpToLoreId}
            onOpenOnMap={onOpenOnMap}
            onFocusCharacterOnMap={onFocusCharacterOnMap}
            onEnlargeImage={(img) => s.setLightboxImage(img)}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleLoreReveal={onToggleLoreReveal}
            onItemAction={onItemAction}
            onPersonaItemAction={onPersonaItemAction}
            onSaveMemories={onSaveMemories}
            onRelocateCharacter={onRelocateCharacter}
            onOverrideCharacterPhysicalState={onOverrideCharacterPhysicalState}
            onOverrideCharacterObjective={onOverrideCharacterObjective}
            onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
            onRemoveLeafAddedCharacter={onRemoveLeafAddedCharacter}
            scheduleContext={scheduleContext}
            campaignCharacters={props.campaignCharacters ?? []}
            activePovActorId={props.activePovActorId ?? null}
            personaCharacterId={props.personaCharacterId ?? null}
            characterRecords={props.characterRecords}
            characterStates={props.characterStates}
            hasUnsavedCodexEditor={s.hasUnsavedCodexEditor}
            scheduleDiscardEpoch={s.scheduleDiscardEpoch}
          />
        </div>
      )}

      {s.mobileTopicsSheetOpen && s.activeSection === "mechanics" && (
        <CodexMobileTopicsSheet
          mechanicsRoots={data.mechanicsTree.roots}
          categoryQuery={s.categoryQuery}
          selectedEntryKey={s.selectedEntryKey}
          effectiveExpandedMechanicsSubcats={data.effectiveExpandedMechanicsSubcats}
          onClose={() => s.setMobileTopicsSheetOpen(false)}
          onChangeCategoryQuery={(q) => s.setCategoryQuery(q)}
          onSearchInputKeyDown={s.handleSearchInputKeyDown}
          onToggleSubcat={toggleMechanicsSubcat}
          onSelectEntry={(key) => s.selectEntryForDetail(key)}
        />
      )}

      {s.lightboxImage && (
        <ImageLightboxModal
          url={s.lightboxImage.url}
          label={s.lightboxImage.label}
          videoUrl={s.lightboxImage.videoUrl}
          videoMimeType={s.lightboxImage.videoMimeType}
          autoPlayVideo={isCampaignMode}
          onClose={() => s.setLightboxImage(null)}
        />
      )}

      <NavigationGuardModal
        prompt={isActive && s.pendingCodexNav ? CODEX_SCHEDULE_LEAVE_GUARD_PROMPT : null}
        onConfirm={s.confirmPendingCodexNav}
        onCancel={s.cancelPendingCodexNav}
      />
    </div>
  );
};
