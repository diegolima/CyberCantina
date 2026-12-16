import React from "react";
import { ArrowLeft, BookOpen, ChevronDown, Compass, Info, Plus } from "lucide-react";
import type {
  CharacterObjectiveOverridePayload,
  CharacterRecord,
  CharacterStateSnapshot,
  CodexReturnTarget,
  ItemEquipActionPayload,
  LocationContainer,
  LocationLoreNodeDraft,
  LocationNode,
  LoreNode,
  MechanicsTopicId,
  MemoryShard,
  PersonaItemActionPayload,
  PersonaRecord,
  PersonaTurnStateSnapshot,
  PhysicalStateOverridePayload,
  TurnNodeRecord,
  WorldLoreCategory,
  WorldPromptContext,
} from "../../../types";
import type { MechanicsArticle } from "../mechanics/mechanicsCatalog";
import type {
  CodexCharacterSubtab,
  MapExternalFocusIntent,
} from "../../../types/appShell";
import { canUndoLeafAddedCharacter } from "../../../utils/midCampaignCharacter";
import { CodexCharacterDetail } from "../CodexCharacterDetail";
import type { CodexCharacterScheduleContext } from "../codexCharacter/CampaignCharacterScheduleTab";
import { CodexLocationDetail } from "../CodexLocationDetail";
import { CodexLoreEditor } from "../CodexLoreEditor";
import {
  getCodexSectionMeta,
  isEditableCodexSection,
  type CodexCampaignCharacterEntry,
  type CodexLocationTreeNode,
  type CodexMajorCharacterItem,
  type CodexSearchHit,
  type CodexSectionId,
  type CodexSectionMeta,
  type EditableCodexSectionId,
} from "../codexHelpers";
import { resolveSelectedCodexCharacterFallback } from "./codexLeaveGuard";
import { CodexMechanicsDetail } from "../mechanics/CodexMechanicsDetail";
import type { MechanicsSearchHit } from "../mechanics/mechanicsHelpers";
import type {
  CodexLightboxImageState,
  ReclassifiedNoticeState,
} from "./useWorldCodexState";

export interface CodexDetailPaneProps {
  worldId: string;
  loreNodes: LoreNode[];
  isCampaignMode: boolean;
  canEditWorldLore: boolean;
  unlockLore: boolean;
  revealedLoreIds: readonly string[];
  isMutatingLocked: boolean;
  activeSection: CodexSectionId | null;
  activeSectionMeta: CodexSectionMeta | null;
  isGlobalSearchMode: boolean;
  globalQuery: string;
  categoryQuery: string;
  selectedEntryKey: string | null;
  globalSearchHits: CodexSearchHit[];
  globalMechanicsHits: MechanicsSearchHit[];
  editableLoreItems: Array<{ lore: LoreNode; isInvalid: boolean }>;
  visibleLocationFlat: CodexLocationTreeNode[];
  majorCharacterItems: CodexMajorCharacterItem[];
  activeMechanicsArticle?: MechanicsArticle;
  pendingWorldLoreTagDrafts: Record<string, string>;
  containers: LocationContainer[];
  locations: LocationNode[];
  visitedContainerIds: string[];
  activeLocationId?: string;
  activeWorldName?: string;
  worldContext?: WorldPromptContext;
  activePersona?: PersonaRecord | null;
  effectivePersonaTurnState: PersonaTurnStateSnapshot | null;
  resolvedCharacterNameMap: Record<string, string>;
  activeBranchTurns: readonly TurnNodeRecord[];
  campaignId?: string;
  isSlimBundle?: boolean;
  resolvedPrimaryCharId: string;
  effectiveLeafTurn: TurnNodeRecord | null;
  charFocusTarget: {
    characterId: string;
    subtab: CodexCharacterSubtab;
    nonce: number;
  } | null;
  reclassifiedNotice: ReclassifiedNoticeState | null;
  artifactUnlinkNotice: string | null;
  highlightedLoreId?: string | null;
  mobileTopicsSheetOpen: boolean;
  titleInputRef: React.RefObject<HTMLInputElement>;
  onMobileBackToList: () => void;
  onOpenMobileTopicsSheet: () => void;
  onOpenMechanicsTopic: (
    topicId: MechanicsTopicId,
    returnTarget?: CodexReturnTarget | null
  ) => void;
  onAddLoreEntry: (sec: EditableCodexSectionId) => void;
  onDismissMoveNotice: () => void;
  onCategoryChange: (lore: LoreNode, nextCategory: WorldLoreCategory) => void;
  onFreezeOrder: (ids: string[]) => void;
  onClearFreezeOrder: () => void;
  onUpdateLore: (loreId: string, patch: Partial<LoreNode>) => void;
  onDraftTagsChange: (loreId: string, draft: string) => void;
  onDuplicateLore: (source: LoreNode) => void;
  onDeleteLore: (target: LoreNode) => void;
  onJumpToLoreId: (loreId: string) => void;
  onOpenOnMap: (kind: "location" | "container", id: string) => void;
  onFocusCharacterOnMap?: (req: MapExternalFocusIntent) => void;
  onEnlargeImage: (img: CodexLightboxImageState) => void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleLoreReveal?: (loreId: string, revealed: boolean) => Promise<void> | void;
  onItemAction?: (payload: ItemEquipActionPayload) => Promise<void> | void;
  onPersonaItemAction?: (payload: PersonaItemActionPayload) => Promise<void> | void;
  onSaveMemories?: (characterId: string, shards: MemoryShard[]) => Promise<void>;
  onRelocateCharacter?: (characterId: string, locationId: string) => Promise<void> | void;
  onOverrideCharacterPhysicalState?: (
    characterId: string,
    payload: PhysicalStateOverridePayload
  ) => Promise<void> | void;
  onOverrideCharacterObjective?: (
    characterId: string,
    payload: CharacterObjectiveOverridePayload
  ) => Promise<void> | void;
  onOverridePlayerPhysicalState?: (
    payload: PhysicalStateOverridePayload
  ) => Promise<void> | void;
  onRemoveLeafAddedCharacter?: (characterId: string) => Promise<void> | void;
  scheduleContext?: CodexCharacterScheduleContext;
  campaignCharacters?: readonly CodexCampaignCharacterEntry[];
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>>;
  hasUnsavedCodexEditor?: boolean;
  scheduleDiscardEpoch?: number;
}

export const CodexDetailPane: React.FC<CodexDetailPaneProps> = (props) => {
  const {
    worldId,
    loreNodes,
    isCampaignMode,
    canEditWorldLore,
    unlockLore,
    revealedLoreIds,
    isMutatingLocked,
    activeSection,
    activeSectionMeta,
    isGlobalSearchMode,
    globalQuery,
    categoryQuery,
    selectedEntryKey,
    globalSearchHits,
    globalMechanicsHits,
    editableLoreItems,
    visibleLocationFlat,
    majorCharacterItems,
    activeMechanicsArticle,
    pendingWorldLoreTagDrafts,
    containers,
    locations,
    visitedContainerIds,
    activeLocationId,
    activeWorldName,
    worldContext,
    activePersona,
    effectivePersonaTurnState,
    resolvedCharacterNameMap,
    activeBranchTurns,
    campaignId,
    isSlimBundle = false,
    resolvedPrimaryCharId,
    effectiveLeafTurn,
    charFocusTarget,
    reclassifiedNotice,
    artifactUnlinkNotice,
    highlightedLoreId = null,
    mobileTopicsSheetOpen,
    titleInputRef,
    onMobileBackToList,
    onOpenMobileTopicsSheet,
    onOpenMechanicsTopic,
    onAddLoreEntry,
    onDismissMoveNotice,
    onCategoryChange,
    onFreezeOrder,
    onClearFreezeOrder,
    onUpdateLore,
    onDraftTagsChange,
    onDuplicateLore,
    onDeleteLore,
    onJumpToLoreId,
    onOpenOnMap,
    onFocusCharacterOnMap,
    onEnlargeImage,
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
    onRemoveLeafAddedCharacter,
    scheduleContext,
    campaignCharacters = [],
    activePovActorId = null,
    personaCharacterId = null,
    characterRecords,
    characterStates,
    hasUnsavedCodexEditor = false,
    scheduleDiscardEpoch = 0,
  } = props;

  const handleFocusCharacterMap =
    onFocusCharacterOnMap ??
    ((req: MapExternalFocusIntent) => {
      if (req.kind !== "transit") onOpenOnMap(req.kind, req.id);
    });

  const renderContent = () => {
    if (isGlobalSearchMode) {
      const hit: CodexSearchHit | undefined = globalSearchHits.find(
        (h) => h.key === selectedEntryKey
      );
      const mechHit = !hit
        ? globalMechanicsHits.find((m) => m.key === selectedEntryKey)
        : undefined;
      const fallbackDirtyChar =
        !hit && !mechHit
          ? resolveSelectedCodexCharacterFallback({
              selectedEntryKey,
              hasUnsavedCodexEditor,
              campaignCharacters,
            })
          : null;
      if (!hit && !mechHit && !fallbackDirtyChar) {
        const totalHits = globalSearchHits.length + globalMechanicsHits.length;
        return (
          <div className="ui-empty-state ui-empty-state--fill">
            {totalHits === 0
              ? `No entries match "${globalQuery.trim()}".`
              : "Select a search result on the left to inspect its details."}
          </div>
        );
      }
      if (mechHit) {
        return (
          <CodexMechanicsDetail
            article={mechHit.article}
            onSelectTopic={(id) => onOpenMechanicsTopic(id, null)}
          />
        );
      }
      if (hit?.kind === "lore" && hit.lore) {
        const lore = hit.lore;
        return (
          <CodexLoreEditor
            lore={lore}
            pendingTagDraft={pendingWorldLoreTagDrafts[lore.id] || ""}
            isCampaignMode={!canEditWorldLore}
            worldId={worldId}
            worldContext={worldContext}
            titleInputRef={titleInputRef}
            reclassifiedNotice={
              reclassifiedNotice?.loreId === lore.id ? reclassifiedNotice : null
            }
            artifactUnlinkNotice={artifactUnlinkNotice}
            onDismissMoveNotice={onDismissMoveNotice}
            onUndoCategoryMove={(prevCat) => onCategoryChange(lore, prevCat)}
            onTitleFocus={() => onFreezeOrder(globalSearchHits.map((h) => h.id))}
            onTitleBlur={onClearFreezeOrder}
            onChangeTitle={(val) => onUpdateLore(lore.id, { title: val })}
            onChangeCategory={(cat) => onCategoryChange(lore, cat)}
            onChangeEventTimestamp={(ts) =>
              onUpdateLore(lore.id, { event_timestamp: ts })
            }
            onChangeIsMajorEvent={(isMajor) =>
              onUpdateLore(lore.id, { is_major_event: isMajor })
            }
            onDraftTagsChange={(draft) => onDraftTagsChange(lore.id, draft)}
            onChangeTags={(tags) => onUpdateLore(lore.id, { entity_tags: tags })}
            onChangeContent={(val) => onUpdateLore(lore.id, { content: val })}
            onDuplicate={() => onDuplicateLore(lore)}
            onDelete={() => onDeleteLore(lore)}
          />
        );
      }
      if (hit?.kind === "location" && hit.location) {
        return (
          <CodexLocationDetail
            kind="location"
            location={hit.location}
            containers={containers}
            locations={locations}
            visitedContainerIds={visitedContainerIds}
            activeLocationId={activeLocationId}
            isCampaignMode={isCampaignMode}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            isMutatingLocked={isMutatingLocked}
            worldContext={worldContext}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleLoreReveal={onToggleLoreReveal}
            onOpenOnMap={onOpenOnMap}
            onEnlargeImage={(url, label, videoUrl, videoMimeType) =>
              onEnlargeImage({ url, label, videoUrl, videoMimeType })
            }
          />
        );
      }
      if (hit?.kind === "container" && hit.container) {
        return (
          <CodexLocationDetail
            kind="container"
            container={hit.container}
            containers={containers}
            locations={locations}
            visitedContainerIds={visitedContainerIds}
            activeLocationId={activeLocationId}
            isCampaignMode={isCampaignMode}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            isMutatingLocked={isMutatingLocked}
            worldContext={worldContext}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onSaveCampaignContainerLore={onSaveCampaignContainerLore}
            onToggleLoreReveal={onToggleLoreReveal}
            onOpenOnMap={onOpenOnMap}
            onEnlargeImage={(url, label, videoUrl, videoMimeType) =>
              onEnlargeImage({ url, label, videoUrl, videoMimeType })
            }
          />
        );
      }
      if (hit?.kind === "persona" && hit.persona) {
        return (
          <CodexCharacterDetail
            kind="persona"
            persona={hit.persona}
            personaTurnState={effectivePersonaTurnState}
            loreNodes={loreNodes}
            onJumpToLore={onJumpToLoreId}
            locations={locations}
            activeWorldName={activeWorldName}
            isCampaignMode={isCampaignMode}
            isMutatingLocked={isMutatingLocked}
            unlockLore={unlockLore}
            onPersonaItemAction={onPersonaItemAction}
            onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
            onOpenMechanicsHelp={(topicId, returnTarget) =>
              onOpenMechanicsTopic(topicId, returnTarget ?? null)
            }
            scheduleContext={scheduleContext}
          />
        );
      }
      const globalCharEntry =
        hit?.kind === "character" ? hit.characterEntry : fallbackDirtyChar;
      if (globalCharEntry) {
        return (
          <CodexCharacterDetail
            key={`character:${globalCharEntry.record.id}:${scheduleDiscardEpoch}`}
            kind="character"
            campaignId={campaignId}
            isSlimBundle={isSlimBundle}
            persona={activePersona}
            personaTurnState={effectivePersonaTurnState}
            characterEntry={globalCharEntry}
            loreNodes={loreNodes}
            onJumpToLore={onJumpToLoreId}
            initialSubtab="bio"
            locations={locations}
            activeWorldName={activeWorldName}
            characterNameMap={resolvedCharacterNameMap}
            activeBranchTurns={activeBranchTurns}
            isMutatingLocked={isMutatingLocked}
            onItemAction={onItemAction}
            onSaveMemories={onSaveMemories}
            onRelocateCharacter={onRelocateCharacter}
            onOverrideCharacterPhysicalState={onOverrideCharacterPhysicalState}
            onOverrideCharacterObjective={onOverrideCharacterObjective}
            unlockLore={unlockLore}
            onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
            onOpenMechanicsHelp={(topicId, returnTarget) =>
              onOpenMechanicsTopic(topicId, returnTarget ?? null)
            }
            canUndoRemove={canUndoLeafAddedCharacter(
              globalCharEntry.record.id,
              globalCharEntry.state,
              resolvedPrimaryCharId ? { character_id: resolvedPrimaryCharId } : null,
              effectiveLeafTurn
            )}
            onRemoveLeafAddedCharacter={onRemoveLeafAddedCharacter}
            isCampaignMode={isCampaignMode}
            activePovActorId={activePovActorId}
            personaCharacterId={personaCharacterId}
            characterRecords={characterRecords}
            characterStates={characterStates}
            onOpenOnMap={handleFocusCharacterMap}
            scheduleContext={scheduleContext}
          />
        );
      }
      return null;
    }

    if (activeSection && isEditableCodexSection(activeSection)) {
      const selectedLore = editableLoreItems.find(
        (item) => item.lore.id === selectedEntryKey
      )?.lore;

      if (!selectedLore) {
        const meta = getCodexSectionMeta(activeSection);
        return (
          <div className="ui-empty-state ui-empty-state--fill">
            {artifactUnlinkNotice && (
              <div
                className="codex-inline-notice codex-inline-notice--amber"
                style={{ marginBottom: 8 }}
              >
                <Info size={13} color="var(--accent-amber)" />
                <span>{artifactUnlinkNotice}</span>
              </div>
            )}
            <BookOpen size={24} color={meta.accentColor} />
            <strong>{meta.label}</strong>
            <p>{meta.description}</p>
            {canEditWorldLore && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onAddLoreEntry(activeSection)}
              >
                <Plus size={13} /> Create first {meta.label} entry
              </button>
            )}
          </div>
        );
      }

      return (
        <CodexLoreEditor
          lore={selectedLore}
          pendingTagDraft={pendingWorldLoreTagDrafts[selectedLore.id] || ""}
          isCampaignMode={!canEditWorldLore}
          worldId={worldId}
          worldContext={worldContext}
          titleInputRef={titleInputRef}
          reclassifiedNotice={
            reclassifiedNotice?.loreId === selectedLore.id ? reclassifiedNotice : null
          }
          artifactUnlinkNotice={artifactUnlinkNotice}
          onDismissMoveNotice={onDismissMoveNotice}
          onUndoCategoryMove={(prevCat) => onCategoryChange(selectedLore, prevCat)}
          onTitleFocus={() =>
            onFreezeOrder(editableLoreItems.map((item) => item.lore.id))
          }
          onTitleBlur={onClearFreezeOrder}
          onChangeTitle={(val) => onUpdateLore(selectedLore.id, { title: val })}
          onChangeCategory={(cat) => onCategoryChange(selectedLore, cat)}
          onChangeEventTimestamp={(ts) =>
            onUpdateLore(selectedLore.id, { event_timestamp: ts })
          }
          onChangeIsMajorEvent={(isMajor) =>
            onUpdateLore(selectedLore.id, { is_major_event: isMajor })
          }
          onDraftTagsChange={(draft) => onDraftTagsChange(selectedLore.id, draft)}
          onChangeTags={(tags) =>
            onUpdateLore(selectedLore.id, { entity_tags: tags })
          }
          onChangeContent={(val) =>
            onUpdateLore(selectedLore.id, { content: val })
          }
          onDuplicate={() => onDuplicateLore(selectedLore)}
          onDelete={() => onDeleteLore(selectedLore)}
        />
      );
    }

    if (activeSection === "locations") {
      const selectedNode = visibleLocationFlat.find((n) => n.key === selectedEntryKey);
      if (!selectedNode) {
        return (
          <div className="ui-empty-state ui-empty-state--fill">
            {categoryQuery.trim()
              ? `No locations or areas match "${categoryQuery.trim()}".`
              : "No locations defined on this world map yet."}
          </div>
        );
      }
      return (
        <CodexLocationDetail
          kind={selectedNode.kind}
          location={selectedNode.location}
          container={selectedNode.container}
          containers={containers}
          locations={locations}
          visitedContainerIds={visitedContainerIds}
          activeLocationId={activeLocationId}
          isCampaignMode={isCampaignMode}
          unlockLore={unlockLore}
          revealedLoreIds={revealedLoreIds}
          isMutatingLocked={isMutatingLocked}
          worldContext={worldContext}
          highlightedLoreId={highlightedLoreId}
          onSaveCampaignLocationLore={onSaveCampaignLocationLore}
          onSaveCampaignContainerLore={onSaveCampaignContainerLore}
          onToggleLoreReveal={onToggleLoreReveal}
          onOpenOnMap={onOpenOnMap}
          onEnlargeImage={(url, label, videoUrl, videoMimeType) =>
            onEnlargeImage({ url, label, videoUrl, videoMimeType })
          }
        />
      );
    }

    if (activeSection === "major_characters") {
      const listedChar = majorCharacterItems.find((m) => m.key === selectedEntryKey);
      const fallbackDirtyChar = !listedChar
        ? resolveSelectedCodexCharacterFallback({
            selectedEntryKey,
            hasUnsavedCodexEditor,
            campaignCharacters,
          })
        : null;
      const selectedChar =
        listedChar ??
        (fallbackDirtyChar
          ? {
              key: `character:${fallbackDirtyChar.record.id}`,
              kind: "character" as const,
              characterEntry: fallbackDirtyChar,
            }
          : selectedEntryKey === null
          ? majorCharacterItems[0]
          : undefined);
      if (!selectedChar) {
        return (
          <div className="ui-empty-state ui-empty-state--fill">
            {categoryQuery.trim()
              ? `No persona or characters match "${categoryQuery.trim()}".`
              : "No active persona or campaign characters in this session."}
          </div>
        );
      }
      const isFocusedChar =
        selectedChar.kind === "character" &&
        selectedChar.characterEntry &&
        charFocusTarget?.characterId === selectedChar.characterEntry.record.id;
      return (
        <CodexCharacterDetail
          key={`${selectedChar.key}:${scheduleDiscardEpoch}`}
          kind={selectedChar.kind}
          campaignId={campaignId}
          isSlimBundle={isSlimBundle}
          persona={selectedChar.kind === "persona" ? selectedChar.persona : activePersona}
          personaTurnState={effectivePersonaTurnState}
          characterEntry={selectedChar.characterEntry}
          loreNodes={loreNodes}
          onJumpToLore={onJumpToLoreId}
          initialSubtab={isFocusedChar ? charFocusTarget.subtab : "bio"}
          focusNonce={isFocusedChar ? charFocusTarget.nonce : 0}
          locations={locations}
          activeWorldName={activeWorldName}
          characterNameMap={resolvedCharacterNameMap}
          activeBranchTurns={activeBranchTurns}
          isMutatingLocked={isMutatingLocked}
          onItemAction={onItemAction}
          onPersonaItemAction={onPersonaItemAction}
          onSaveMemories={onSaveMemories}
          onRelocateCharacter={onRelocateCharacter}
          onOverrideCharacterPhysicalState={onOverrideCharacterPhysicalState}
          onOverrideCharacterObjective={onOverrideCharacterObjective}
          unlockLore={unlockLore}
          onOverridePlayerPhysicalState={onOverridePlayerPhysicalState}
          onOpenMechanicsHelp={(topicId, returnTarget) =>
            onOpenMechanicsTopic(topicId, returnTarget ?? null)
          }
          canUndoRemove={
            selectedChar.kind === "character" && selectedChar.characterEntry
              ? canUndoLeafAddedCharacter(
                  selectedChar.characterEntry.record.id,
                  selectedChar.characterEntry.state,
                  resolvedPrimaryCharId ? { character_id: resolvedPrimaryCharId } : null,
                  effectiveLeafTurn
                )
              : false
          }
          onRemoveLeafAddedCharacter={onRemoveLeafAddedCharacter}
          isCampaignMode={isCampaignMode}
          activePovActorId={activePovActorId}
          personaCharacterId={personaCharacterId}
          characterRecords={characterRecords}
          characterStates={characterStates}
          onOpenOnMap={handleFocusCharacterMap}
          scheduleContext={scheduleContext}
        />
      );
    }

    if (activeSection === "mechanics") {
      if (!activeMechanicsArticle) {
        return (
          <div className="ui-empty-state ui-empty-state--fill">
            {categoryQuery.trim()
              ? `No Game Mechanics guides match "${categoryQuery.trim()}".`
              : "Select a Game Mechanics topic on the left."}
          </div>
        );
      }
      return (
        <CodexMechanicsDetail
          article={activeMechanicsArticle}
          onSelectTopic={(id) => onOpenMechanicsTopic(id)}
        />
      );
    }

    return null;
  };

  return (
    <div className="codex-right-pane">
      <div className="codex-mobile-detail-bar">
        <button
          type="button"
          className="btn btn-sm codex-mobile-back-btn"
          onClick={onMobileBackToList}
        >
          <ArrowLeft size={13} aria-hidden="true" />
          <span>
            {isGlobalSearchMode
              ? "Results"
              : activeSection === "mechanics"
              ? "Topics"
              : activeSectionMeta?.label ?? "Entries"}
          </span>
        </button>

        {activeSection === "mechanics" && (
          <button
            type="button"
            className="btn btn-sm codex-mobile-topic-picker-btn"
            aria-expanded={mobileTopicsSheetOpen}
            aria-haspopup="dialog"
            onClick={onOpenMobileTopicsSheet}
          >
            <Compass size={13} color="var(--accent-cyan)" aria-hidden="true" />
            <span className="codex-mobile-topic-picker-label">
              {activeMechanicsArticle
                ? activeMechanicsArticle.shortTitle ?? activeMechanicsArticle.title
                : "Browse Topics"}
            </span>
            <ChevronDown size={12} aria-hidden="true" />
          </button>
        )}
      </div>

      {renderContent()}
    </div>
  );
};
