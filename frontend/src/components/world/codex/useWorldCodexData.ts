import { useEffect, useMemo, useState } from "react";
import { api } from "../../../api";
import type {
  CharacterObjectiveOverridePayload,
  CharacterRecord,
  CharacterStateSnapshot,
  ItemEquipActionPayload,
  LocationContainer,
  LocationLoreNodeDraft,
  LocationNode,
  LoreNode,
  MechanicsSubcategoryId,
  MemoryShard,
  PartyRecord,
  PersonaItemActionPayload,
  PersonaRecord,
  PersonaTurnStateSnapshot,
  PhysicalStateOverridePayload,
  TurnNodeRecord,
  WorldPromptContext,
} from "../../../types";
import type {
  CodexFocusRequest,
  MapExternalFocusIntent,
} from "../../../types/appShell";
import type { CodexCharacterScheduleContext } from "../codexCharacter/CampaignCharacterScheduleTab";
import {
  CODEX_SECTIONS,
  buildCodexLocationTree,
  buildCodexMajorCharacterList,
  collectAllContainerIds,
  countInvalidWorldLoreBySection,
  filterAndRankWorldLore,
  flattenVisibleLocationTree,
  getCodexSectionMeta,
  getLoreDisplayTitle,
  isEditableCodexSection,
  searchAllCodexEntries,
  type CodexCampaignCharacterEntry,
  type CodexSectionId,
  type EditableCodexSectionId,
} from "../codexHelpers";
import {
  DEFAULT_MECHANICS_TOPIC_ID,
  buildMechanicsTree,
  collectAllMechanicsSubcategoryIds,
  extractMechanicsTopicIdFromKey,
  flattenVisibleMechanicsTree,
  getMechanicsArticle,
  searchMechanicsArticles,
} from "../mechanics/mechanicsHelpers";

export interface WorldCodexTabProps {
  worldId: string;
  isActive: boolean;
  isCampaignMode: boolean;
  unlockLore?: boolean;
  revealedLoreIds?: readonly string[];
  isMutatingLocked?: boolean;
  campaignId?: string;
  isSlimBundle?: boolean;
  loreNodes: LoreNode[];
  pendingWorldLoreTagDrafts: Record<string, string>;
  containers: LocationContainer[];
  locations: LocationNode[];
  visitedContainerIds?: string[];
  activeLocationId?: string;
  activeWorldName?: string;
  worldContext?: WorldPromptContext;
  activePersona?: PersonaRecord | null;
  activePersonaTurnState?: PersonaTurnStateSnapshot | null;
  campaignCharacters?: CodexCampaignCharacterEntry[];
  metCharacterIds?: readonly string[];
  activeParties?: readonly PartyRecord[];
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>>;
  characterNameMap?: Record<string, string>;
  activeBranchTurns?: readonly TurnNodeRecord[];
  externalFocusRequest?: CodexFocusRequest | null;
  initialSection?: CodexSectionId | null;
  initialGlobalQuery?: string;
  initialExpandedContainerIds?: readonly string[];
  initialMobilePane?: "list" | "detail";
  onUpdateLoreNodes: (updater: (prev: LoreNode[]) => LoreNode[]) => void;
  onUpdatePendingTagDrafts: (
    updater: (prev: Record<string, string>) => Record<string, string>
  ) => void;
  onMarkDirty: () => void;
  onOpenOnMap: (kind: "location" | "container", id: string) => void;
  onFocusCharacterOnMap?: (req: MapExternalFocusIntent) => void;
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
  onReturnToWorldTab?: (tab: "map" | "settings") => void;
  onReturnToStoryMajorEvents?: () => void;
  campaignPrimaryCharacterId?: string;
  leafTurn?: TurnNodeRecord | null;
  onOpenAddCharacterModal?: () => void;
  onRemoveLeafAddedCharacter?: (characterId: string) => Promise<void> | void;
  scheduleContext?: CodexCharacterScheduleContext;
}

export interface UseWorldCodexDataInput {
  props: WorldCodexTabProps;
  activeSection: CodexSectionId | null;
  globalQuery: string;
  categoryQuery: string;
  selectedEntryKey: string | null;
  expandedContainerIds: Set<string>;
  expandedMechanicsSubcats: Set<MechanicsSubcategoryId>;
  frozenOrderIds: string[] | null;
}

export function useWorldCodexData({
  props,
  activeSection,
  globalQuery,
  categoryQuery,
  selectedEntryKey,
  expandedContainerIds,
  expandedMechanicsSubcats,
  frozenOrderIds,
}: UseWorldCodexDataInput) {
  const {
    isCampaignMode,
    unlockLore = false,
    revealedLoreIds = [],
    campaignId,
    loreNodes,
    pendingWorldLoreTagDrafts,
    containers,
    locations,
    activePersona,
    activePersonaTurnState,
    campaignCharacters = [],
    metCharacterIds,
    activeParties,
    activePovActorId,
    personaCharacterId,
    characterRecords,
    characterNameMap,
    activeBranchTurns = [],
    campaignPrimaryCharacterId,
    leafTurn,
  } = props;

  const povContext = useMemo(
    () => ({
      active_pov_actor_id: activePovActorId ?? null,
      persona_character_id: personaCharacterId ?? null,
    }),
    [activePovActorId, personaCharacterId]
  );

  const effectiveLeafTurn =
    leafTurn ??
    (activeBranchTurns.length > 0
      ? activeBranchTurns[activeBranchTurns.length - 1]
      : null);
  const resolvedPrimaryCharId =
    campaignPrimaryCharacterId ??
    campaignCharacters.find((c) => c.isPrimary)?.record.id ??
    "";
  const canEditWorldLore = !isCampaignMode || (unlockLore && !(props.isMutatingLocked ?? false));
  const isGlobalSearchMode = activeSection === null && globalQuery.trim().length > 0;
  const isTwoPaneMode = activeSection !== null || isGlobalSearchMode;

  const invalidCountsBySection = useMemo(
    () =>
      !canEditWorldLore
        ? {
            history_culture: 0,
            factions_figures: 0,
            items_artifacts: 0,
            rumors_threats: 0,
          }
        : countInvalidWorldLoreBySection(loreNodes, pendingWorldLoreTagDrafts),
    [canEditWorldLore, loreNodes, pendingWorldLoreTagDrafts]
  );

  const [fetchedPersonaState, setFetchedPersonaState] =
    useState<PersonaTurnStateSnapshot | null>(null);

  useEffect(() => {
    if (
      !isCampaignMode ||
      !activePersona ||
      activePersonaTurnState !== undefined ||
      !campaignId
    ) {
      return;
    }
    let cancelled = false;
    api
      .getCampaignPersonaState(campaignId)
      .then((snap) => {
        if (!cancelled) setFetchedPersonaState(snap);
      })
      .catch(() => {
        if (!cancelled) setFetchedPersonaState(null);
      });
    return () => {
      cancelled = true;
    };
  }, [isCampaignMode, activePersona, activePersonaTurnState, campaignId]);

  const effectivePersonaTurnState =
    activePersonaTurnState !== undefined ? activePersonaTurnState : fetchedPersonaState;

  const hubSectionData = useMemo(() => {
    const locTree = buildCodexLocationTree(containers, locations, {
      isCampaignMode,
      unlockLore,
      revealedLoreIds,
    });
    const castItems = isCampaignMode
      ? buildCodexMajorCharacterList(activePersona, campaignCharacters, "", {
          unlockLore,
          metCharacterIds,
          activeParties,
          povContext,
        })
      : [];

    return CODEX_SECTIONS.map((sec) => {
      if (sec.id === "locations") {
        const preview = locTree.roots.slice(0, 3).map((n) => n.name || "Unnamed");
        const countText =
          containers.length > 0
            ? `${locations.length} ${locations.length === 1 ? "location" : "locations"} · ${containers.length} ${containers.length === 1 ? "area" : "areas"}`
            : `${locations.length} ${locations.length === 1 ? "location" : "locations"}`;
        return {
          sec,
          count: locations.length + containers.length,
          countText,
          invalidCount: 0,
          preview,
          disabled: false,
        };
      }
      if (sec.id === "major_characters") {
        const preview = isCampaignMode
          ? castItems.slice(0, 3).map((item) => item.title)
          : [];
        const charCount = castItems.filter((item) => item.kind === "character").length;
        const countText = !isCampaignMode
          ? "Campaign only"
          : activePersona
            ? `1 persona · ${charCount} ${charCount === 1 ? "character" : "characters"}`
            : `${charCount} ${charCount === 1 ? "character" : "characters"}`;
        return {
          sec,
          count: isCampaignMode ? castItems.length : 0,
          countText,
          invalidCount: 0,
          preview,
          disabled: !isCampaignMode,
        };
      }
      const editableId = sec.id as EditableCodexSectionId;
      const ranked = filterAndRankWorldLore(loreNodes, {
        sectionId: editableId,
        pendingDrafts: pendingWorldLoreTagDrafts,
      });
      return {
        sec,
        count: ranked.length,
        countText: `${ranked.length} ${ranked.length === 1 ? "entry" : "entries"}`,
        invalidCount: invalidCountsBySection[editableId] ?? 0,
        preview: ranked.slice(0, 3).map((r) => getLoreDisplayTitle(r.lore.title)),
        disabled: false,
      };
    });
  }, [
    containers,
    locations,
    isCampaignMode,
    unlockLore,
    revealedLoreIds,
    activePersona,
    campaignCharacters,
    loreNodes,
    pendingWorldLoreTagDrafts,
    invalidCountsBySection,
    metCharacterIds,
    activeParties,
    povContext,
  ]);

  const globalSearchHits = useMemo(() => {
    if (!isGlobalSearchMode) return [];
    return searchAllCodexEntries({
      loreNodes,
      containers,
      locations,
      activePersona,
      campaignCharacters,
      pendingDrafts: pendingWorldLoreTagDrafts,
      query: globalQuery,
      isCampaignMode,
      unlockLore,
      revealedLoreIds,
      frozenOrderIds,
      povContext,
    });
  }, [
    isGlobalSearchMode,
    loreNodes,
    containers,
    locations,
    activePersona,
    campaignCharacters,
    pendingWorldLoreTagDrafts,
    globalQuery,
    isCampaignMode,
    unlockLore,
    revealedLoreIds,
    frozenOrderIds,
    povContext,
  ]);

  const globalMechanicsHits = useMemo(() => {
    if (!isGlobalSearchMode) return [];
    return searchMechanicsArticles(globalQuery);
  }, [isGlobalSearchMode, globalQuery]);

  const editableLoreItems = useMemo(() => {
    if (!activeSection || !isEditableCodexSection(activeSection)) return [];
    return filterAndRankWorldLore(loreNodes, {
      sectionId: activeSection,
      query: categoryQuery,
      pendingDrafts: pendingWorldLoreTagDrafts,
      frozenOrderIds,
    });
  }, [
    activeSection,
    loreNodes,
    categoryQuery,
    pendingWorldLoreTagDrafts,
    frozenOrderIds,
  ]);

  const locationTree = useMemo(() => {
    if (activeSection !== "locations") {
      return { roots: [], autoExpandedContainerIds: new Set<string>() };
    }
    return buildCodexLocationTree(containers, locations, {
      query: categoryQuery,
      isCampaignMode,
      unlockLore,
      revealedLoreIds,
    });
  }, [
    activeSection,
    containers,
    locations,
    categoryQuery,
    isCampaignMode,
    unlockLore,
    revealedLoreIds,
  ]);

  const effectiveExpandedContainerIds = useMemo(() => {
    if (categoryQuery.trim()) {
      return new Set<string>([
        ...expandedContainerIds,
        ...locationTree.autoExpandedContainerIds,
      ]);
    }
    return expandedContainerIds;
  }, [expandedContainerIds, locationTree.autoExpandedContainerIds, categoryQuery]);

  const visibleLocationFlat = useMemo(() => {
    if (activeSection !== "locations") return [];
    return flattenVisibleLocationTree(locationTree.roots, effectiveExpandedContainerIds);
  }, [activeSection, locationTree.roots, effectiveExpandedContainerIds]);

  const majorCharacterItems = useMemo(() => {
    if (activeSection !== "major_characters" || !isCampaignMode) return [];
    return buildCodexMajorCharacterList(
      activePersona,
      campaignCharacters,
      categoryQuery,
      { unlockLore, metCharacterIds, activeParties, povContext }
    );
  }, [
    activeSection,
    isCampaignMode,
    activePersona,
    campaignCharacters,
    categoryQuery,
    unlockLore,
    metCharacterIds,
    activeParties,
    povContext,
  ]);

  const mechanicsTree = useMemo(() => {
    if (activeSection !== "mechanics") {
      return {
        roots: [],
        autoExpandedSubcategoryIds: new Set<MechanicsSubcategoryId>(),
      };
    }
    return buildMechanicsTree(categoryQuery);
  }, [activeSection, categoryQuery]);

  const effectiveExpandedMechanicsSubcats = useMemo(() => {
    if (categoryQuery.trim()) {
      return new Set<MechanicsSubcategoryId>([
        ...expandedMechanicsSubcats,
        ...mechanicsTree.autoExpandedSubcategoryIds,
      ]);
    }
    return expandedMechanicsSubcats;
  }, [expandedMechanicsSubcats, mechanicsTree.autoExpandedSubcategoryIds, categoryQuery]);

  const visibleMechanicsFlat = useMemo(() => {
    if (activeSection !== "mechanics") return [];
    return flattenVisibleMechanicsTree(
      mechanicsTree.roots,
      effectiveExpandedMechanicsSubcats
    );
  }, [activeSection, mechanicsTree.roots, effectiveExpandedMechanicsSubcats]);

  const visibleRowKeys = useMemo<string[]>(() => {
    if (isGlobalSearchMode) {
      return [
        ...globalSearchHits.map((h) => h.key),
        ...globalMechanicsHits.map((h) => h.key),
      ];
    }
    if (!activeSection) return [];
    if (isEditableCodexSection(activeSection)) {
      return editableLoreItems.map((item) => item.lore.id);
    }
    if (activeSection === "locations") {
      return visibleLocationFlat.map((n) => n.key);
    }
    if (activeSection === "major_characters") {
      return majorCharacterItems.map((m) => m.key);
    }
    if (activeSection === "mechanics") {
      return visibleMechanicsFlat.map((m) => m.key);
    }
    return [];
  }, [
    isGlobalSearchMode,
    globalSearchHits,
    globalMechanicsHits,
    activeSection,
    editableLoreItems,
    visibleLocationFlat,
    majorCharacterItems,
    visibleMechanicsFlat,
  ]);

  const resolvedCharacterNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const [cid, rec] of Object.entries(characterRecords ?? {})) {
      const n = rec?.name?.trim();
      if (n) map[cid] = n;
    }
    for (const entry of campaignCharacters) {
      const n = entry.record.name?.trim();
      if (n) map[entry.record.id] = n;
    }
    const pName = activePersona?.name?.trim();
    if (personaCharacterId && pName && !map[personaCharacterId]) {
      map[personaCharacterId] = pName;
    }
    for (const [cid, cname] of Object.entries(characterNameMap ?? {})) {
      const n = cname?.trim();
      if (n) map[cid] = n;
    }
    return map;
  }, [
    characterRecords,
    campaignCharacters,
    activePersona?.name,
    personaCharacterId,
    characterNameMap,
  ]);

  const activeMechanicsArticle = useMemo(() => {
    if (activeSection !== "mechanics") return undefined;
    const selectedTopicId = extractMechanicsTopicIdFromKey(selectedEntryKey);
    return (
      (selectedTopicId ? getMechanicsArticle(selectedTopicId) : undefined) ??
      (!categoryQuery.trim() ? getMechanicsArticle(DEFAULT_MECHANICS_TOPIC_ID) : undefined)
    );
  }, [activeSection, selectedEntryKey, categoryQuery]);

  const activeSectionMeta = activeSection ? getCodexSectionMeta(activeSection) : null;
  const allLocationContainerIds = useMemo(
    () => collectAllContainerIds(locationTree.roots),
    [locationTree.roots]
  );
  const allMechanicsSubcategoryIds = useMemo(
    () => collectAllMechanicsSubcategoryIds(mechanicsTree.roots),
    [mechanicsTree.roots]
  );
  const totalGlobalSearchCount = globalSearchHits.length + globalMechanicsHits.length;

  return {
    effectiveLeafTurn,
    resolvedPrimaryCharId,
    canEditWorldLore,
    isGlobalSearchMode,
    isTwoPaneMode,
    invalidCountsBySection,
    effectivePersonaTurnState,
    hubSectionData,
    globalSearchHits,
    globalMechanicsHits,
    editableLoreItems,
    locationTree,
    effectiveExpandedContainerIds,
    visibleLocationFlat,
    majorCharacterItems,
    mechanicsTree,
    effectiveExpandedMechanicsSubcats,
    visibleMechanicsFlat,
    visibleRowKeys,
    resolvedCharacterNameMap,
    activeMechanicsArticle,
    activeSectionMeta,
    allLocationContainerIds,
    allMechanicsSubcategoryIds,
    totalGlobalSearchCount,
  };
}
