import { api } from "../../../api";
import {
  LOCATION_LORE_CATEGORIES,
  WORLD_LORE_CATEGORIES,
  type AppSettings,
  type CampaignWorldSettings,
  type CharacterObjectiveOverridePayload,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type EdgeBranchLockUpdatePayload,
  type ItemEquipActionPayload,
  type LocationContainer,
  type LocationEdge,
  type LocationLoreCategory,
  type LocationLoreNodeDraft,
  type LocationNode,
  type LocationProp,
  type LoreNode,
  type MemoryShard,
  type MovementLinkOverride,
  type MovementPlanSuggestPayload,
  type MovementPlanSuggestResponse,
  type MovementPlanUpdatePayload,
  type PartyRecord,
  type PersonaItemActionPayload,
  type PersonaRecord,
  type PersonaTurnStateSnapshot,
  type PhysicalStateOverridePayload,
  type TurnNodeRecord,
  type WorldGlobalRules,
  type WorldLoreCategory,
  type WorldLoreNodeDraft,
  type WorldRecord,
} from "../../../types";
import type { CodexFocusRequest, WorldTab } from "../../../types/appShell";
import type {
  BundledCharacterModalState,
  BundledCharacterSyncEvent,
} from "../../../hooks/useWorkspaceModalSync";
import { normalizeTagList } from "../../TagChipsInput";
import type { WorldSheetDirtyRegistryStore } from "./worldSheetDirtyRegistry";
import {
  computeUnreachableLocationIds,
  validateContainersState,
} from "../../map/mapValidation";
import { filterRemainingUnsupportedFields } from "../../../utils/unsupportedFields";
import {
  type CodexCampaignCharacterEntry,
  isWorldLoreEntryValid,
} from "../codexHelpers";

export interface WorldInspectorModalProps {
  world: WorldRecord;
  onClose: () => void;
  onSaved: (updated: WorldRecord, closeModal?: boolean) => void;
  mode?: "inspector" | "wizard" | "campaign";
  initialTab?: WorldTab | "lore";
  campaignWorldSettings?: CampaignWorldSettings;
  onSaveCampaignWorldSettings?: (
    settings: CampaignWorldSettings
  ) => Promise<void> | void;
  onSaveCampaignWorldLore?: (
    loreNodes: WorldLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleCampaignLoreReveal?: (
    loreId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onToggleCampaignEdgeReveal?: (
    edgeId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onToggleCampaignPropReveal?: (
    propId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onTransferCampaignProp?: (
    propId: string,
    holderId: string
  ) => Promise<void> | void;
  onSaveCampaignMap?: (payload: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => Promise<void> | void;
  revealedLoreIds?: readonly string[];
  revealedEdgeIds?: readonly string[];
  revealedPropIds?: readonly string[];
  visitedLocationIds?: readonly string[];
  metCharacterIds?: readonly string[];
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
  parties?: PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  worldTimestamp?: string | null;
  isMutatingLocked?: boolean;
  onBackToSeed?: () => void;
  onCommitDraft?: (payload: {
    name: string;
    global_rules: WorldGlobalRules;
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
    lore_nodes: LoreNode[];
  }) => Promise<WorldRecord>;
  activePersona?: PersonaRecord | null;
  activePersonaTurnState?: PersonaTurnStateSnapshot | null;
  activePovTurnState?: PersonaTurnStateSnapshot | null;
  campaignId?: string;
  isSlimBundle?: boolean;
  campaignCharacters?: CodexCampaignCharacterEntry[];
  activeLocationId?: string;
  visitedContainerIds?: string[];
  appSettings?: AppSettings | null;
  isAdmin?: boolean;
  activeBranchTurns?: readonly TurnNodeRecord[];
  initialCodexFocus?: CodexFocusRequest | null;
  onToggleItemEquip?: (payload: ItemEquipActionPayload) => Promise<void> | void;
  onMutatePersonaItem?: (payload: PersonaItemActionPayload) => Promise<void> | void;
  onUpdateCampaignMemories?: (
    characterId: string,
    shards: MemoryShard[]
  ) => Promise<void>;
  onOverrideCharacterLocation?: (
    characterId: string,
    locationId: string
  ) => Promise<void> | void;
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
  onRequestSeedUpdate?: (world: WorldRecord) => void;
  campaignPrimaryCharacterId?: string;
  leafTurn?: TurnNodeRecord | null;
  onOpenAddCharacterModal?: () => void;
  onRemoveLeafAddedCharacter?: (characterId: string) => Promise<void> | void;
  onPatchCharacterMovementPlan?: (
    characterId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  onOpenPartyModal?: (focusPartyId?: string) => void;
  onSaveWorldToLibrary?: () => void;
  onReturnToStoryMajorEvents?: () => void;
  workspaceGmTrigger?: React.ReactNode;
  onDirtyChange?: (dirty: boolean) => void;
  defaultStartingCharsByLocationId?: Record<string, string[]>;
  renderBundledCharWorkspaceGmTrigger?: (
    char: CharacterRecord,
    world: { id: string; name: string }
  ) => React.ReactNode;
  onRestoreWorldWorkspaceGmContext?: (
    world: { id: string; name: string },
    expectedCharId?: string
  ) => void;
  onRemapBundledCharWorkspaceGmContext?: (
    oldId: string,
    newId: string,
    newLabel: string
  ) => void;
  onBundledCharModalStateChange?: (state: BundledCharacterModalState) => void;
  worldCastSyncRevision?: number;
  bundledCastSyncRevision?: number;
  lastBundledCharacterSync?: BundledCharacterSyncEvent | null;
  edgeBlockOverrides?: Readonly<Record<string, boolean>>;
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
  onUpdatePlayerAccess?: (next: MovementLinkOverride[]) => Promise<unknown> | void;
  isUpdatingAccess?: boolean;
  accessActionError?: string | null;
}

export function createInitialWorldGlobalRules(
  globalRules: WorldGlobalRules
): WorldGlobalRules {
  return {
    describe_on_first_visit: true,
    auto_spawn_props_on_search_crit: false,
    auto_extract_party_routines: false,
    auto_extract_appointments: false,
    remote_comms_enabled: true,
    remote_comms_medium: "",
    ...globalRules,
  };
}

export function cloneWorldContainers(
  containers: LocationContainer[] | undefined
): LocationContainer[] {
  return (containers ?? []).map((cont) => ({
    ...cont,
    environmental_tags: [...(cont.environmental_tags ?? [])],
    lore_nodes: (cont.lore_nodes ?? []).map((ln) => ({
      ...ln,
      entity_tags: [...(ln.entity_tags ?? [])],
    })),
  }));
}

export function cloneWorldLocations(locations: LocationNode[]): LocationNode[] {
  return locations
    .filter((loc) => !loc.created_at_turn_id)
    .map((loc) => ({
      ...loc,
      environmental_tags: [...loc.environmental_tags],
      lore_nodes: (loc.lore_nodes ?? []).map((ln) => ({
        ...ln,
        entity_tags: [...(ln.entity_tags ?? [])],
      })),
      props: (loc.props ?? []).map((prop) => ({
        ...prop,
        flags: [...(prop.flags ?? [])],
      })),
    }));
}

export function cloneWorldEdges(edges: LocationEdge[]): LocationEdge[] {
  return edges
    .filter((edge) => !edge.created_at_turn_id)
    .map((edge) => ({ ...edge }));
}

export function cloneWorldLoreNodes(loreNodes: LoreNode[]): LoreNode[] {
  return loreNodes.map((lore) => ({
    ...lore,
    category: WORLD_LORE_CATEGORIES.includes(lore.category as WorldLoreCategory)
      ? (lore.category as WorldLoreCategory)
      : "faction",
    entity_tags: [...lore.entity_tags],
  }));
}

export function computeWorldValidationCounts(params: {
  locations: LocationNode[];
  edges: LocationEdge[];
  containers: LocationContainer[];
  effectiveLocations: LocationNode[];
  effectiveLoreNodes: LoreNode[];
  pendingWorldLoreTagDrafts: Record<string, string>;
}) {
  const {
    locations,
    edges,
    containers,
    effectiveLocations,
    effectiveLoreNodes,
    pendingWorldLoreTagDrafts,
  } = params;
  const reachabilityReport = computeUnreachableLocationIds(locations, edges);
  const containerValidationErrors = validateContainersState(containers, locations);
  const mapHasBlockingErrors =
    Boolean(reachabilityReport.starterError) ||
    reachabilityReport.unreachableIds.length > 0 ||
    containerValidationErrors.length > 0;

  const invalidWorldLoreCount = effectiveLoreNodes.filter(
    (lore) => !isWorldLoreEntryValid(lore, pendingWorldLoreTagDrafts[lore.id])
  ).length;

  const invalidLocationLoreCount = effectiveLocations.reduce((acc, loc) => {
    const locInvalid = (loc.lore_nodes ?? []).filter(
      (ln) =>
        !ln.title.trim() ||
        !ln.content.trim() ||
        !LOCATION_LORE_CATEGORIES.includes(ln.category as LocationLoreCategory) ||
        !ln.entity_tags ||
        ln.entity_tags.length === 0
    ).length;
    return acc + locInvalid;
  }, 0);

  const locationsWithLoreCount = effectiveLocations.reduce(
    (acc, loc) => acc + (loc.lore_nodes?.length ?? 0),
    0
  );

  return {
    reachabilityReport,
    containerValidationErrors,
    mapHasBlockingErrors,
    invalidWorldLoreCount,
    invalidLocationLoreCount,
    locationsWithLoreCount,
  };
}

export async function saveWorldInspectorChanges(params: {
  closeAfter: boolean;
  mode: "inspector" | "wizard" | "campaign";
  isCampaignMode: boolean;
  world: WorldRecord;
  activeWorldId: string;
  activeTab: WorldTab;
  name: string;
  globalRules: WorldGlobalRules;
  containers: LocationContainer[];
  locations: LocationNode[];
  edges: LocationEdge[];
  loreNodes: LoreNode[];
  pendingWorldLoreTagDrafts: Record<string, string>;
  unsupportedFields: Record<string, unknown>;
  stagedUnsupportedDeletes: Set<string>;
  campaignUnlockLore: boolean;
  dirtyRegistry: WorldSheetDirtyRegistryStore;
  isDirty: boolean;
  campaignDescribeFirstVisit: boolean;
  campaignAutoSpawnOnSearchCrit: boolean;
  campaignAutoExtractPartyRoutines: boolean;
  campaignAutoExtractAppointments?: boolean;
  campaignRemoteCommsEnabled?: boolean;
  campaignRemoteCommsMedium?: string;
  focusNonceRef: React.MutableRefObject<number>;
  onSaveCampaignWorldSettings?: (
    settings: CampaignWorldSettings
  ) => Promise<void> | void;
  onSaveCampaignWorldLore?: (
    loreNodes: WorldLoreNodeDraft[]
  ) => Promise<void> | void;
  onCommitDraft?: (payload: {
    name: string;
    global_rules: WorldGlobalRules;
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
    lore_nodes: LoreNode[];
  }) => Promise<WorldRecord>;
  onSaved: (updated: WorldRecord, closeModal?: boolean) => void;
  setActiveTab: (tab: WorldTab) => void;
  setCodexFocusRequest: (req: CodexFocusRequest | null) => void;
  setError: (err: string | null) => void;
  setSaving: (val: boolean) => void;
  setCampaignWorldLoreDirty: (val: boolean) => void;
  setPendingWorldLoreTagDrafts: (drafts: Record<string, string>) => void;
  setIsDirty: (val: boolean) => void;
  setJustSaved: (val: boolean) => void;
  setLoreNodes: (nodes: LoreNode[]) => void;
  setContainers: (conts: LocationContainer[]) => void;
  setLocations: (locs: LocationNode[]) => void;
  setStagedUnsupportedDeletes: (s: Set<string>) => void;
  syncStateFromSavedWorld: (updated: WorldRecord) => void;
}): Promise<boolean> {
  const {
    closeAfter,
    mode,
    isCampaignMode,
    world,
    activeWorldId,
    activeTab,
    name,
    globalRules,
    containers,
    locations,
    edges,
    loreNodes,
    pendingWorldLoreTagDrafts,
    unsupportedFields,
    stagedUnsupportedDeletes,
    campaignUnlockLore,
    dirtyRegistry,
    isDirty,
    campaignDescribeFirstVisit,
    campaignAutoSpawnOnSearchCrit,
    campaignAutoExtractPartyRoutines,
    campaignAutoExtractAppointments = false,
    campaignRemoteCommsEnabled = true,
    campaignRemoteCommsMedium = "",
    focusNonceRef,
    onSaveCampaignWorldSettings,
    onSaveCampaignWorldLore,
    onCommitDraft,
    onSaved,
    setActiveTab,
    setCodexFocusRequest,
    setError,
    setSaving,
    setCampaignWorldLoreDirty,
    setPendingWorldLoreTagDrafts,
    setIsDirty,
    setJustSaved,
    setLoreNodes,
    setContainers,
    setLocations,
    setStagedUnsupportedDeletes,
    syncStateFromSavedWorld,
  } = params;

  if (isCampaignMode) {
    let flushedCampaignLore: WorldLoreNodeDraft[] | null = null;
    if (
      campaignUnlockLore &&
      dirtyRegistry.isDirty("campaign-world-lore") &&
      onSaveCampaignWorldLore
    ) {
      const flushed = loreNodes.map((lore) => {
        const pendingRaw = pendingWorldLoreTagDrafts[lore.id] || "";
        const pendingParts = pendingRaw
          .split(/[,;\n]+/)
          .map((s) => s.trim())
          .filter(Boolean);
        const effectiveTags = normalizeTagList(lore.entity_tags || [], pendingParts);
        const nextCat = WORLD_LORE_CATEGORIES.includes(lore.category as WorldLoreCategory)
          ? (lore.category as WorldLoreCategory)
          : "faction";
        const cleanTs =
          nextCat === "history" && lore.event_timestamp?.trim()
            ? lore.event_timestamp.trim().slice(0, 64)
            : null;
        return {
          id: lore.id.startsWith("new_lore_") ? null : lore.id,
          title: lore.title.trim(),
          content: lore.content.trim(),
          category: nextCat,
          entity_tags: effectiveTags,
          event_timestamp: cleanTs,
          is_major_event: nextCat === "history" && Boolean(lore.is_major_event),
        };
      });
      for (let i = 0; i < flushed.length; i++) {
        const item = flushed[i];
        if (!item.title || !item.content || item.entity_tags.length === 0) {
          setActiveTab("codex");
          setCodexFocusRequest({
            loreId: loreNodes[i].id,
            nonce: ++focusNonceRef.current,
          });
          setError(
            `Codex entry #${i + 1} ("${item.title || "Untitled"}") requires a title, content, and at least 1 trigger keyword.`
          );
          return false;
        }
      }
      flushedCampaignLore = flushed;
    }

    setSaving(true);
    setError(null);
    try {
      const subResult = await dirtyRegistry.saveAllDirty({
        onFocusTab: setActiveTab,
        filter: (entry) => entry.id !== "campaign-world-lore",
      });
      if (!subResult.ok) {
        setError(subResult.error || "Unable to save sub-editor changes.");
        return false;
      }
      if (isDirty && onSaveCampaignWorldSettings) {
        await onSaveCampaignWorldSettings({
          describe_on_first_visit: campaignDescribeFirstVisit,
          unlock_lore: campaignUnlockLore,
          auto_spawn_props_on_search_crit: campaignAutoSpawnOnSearchCrit,
          auto_extract_party_routines: campaignAutoExtractPartyRoutines,
          auto_extract_appointments: campaignAutoExtractAppointments,
          remote_comms_enabled: campaignRemoteCommsEnabled,
          remote_comms_medium: campaignRemoteCommsMedium.trim().slice(0, 60),
        });
      }
      if (flushedCampaignLore !== null && onSaveCampaignWorldLore) {
        await onSaveCampaignWorldLore(flushedCampaignLore);
        dirtyRegistry.setDirty("campaign-world-lore", false);
        setCampaignWorldLoreDirty(false);
        setPendingWorldLoreTagDrafts({});
      }
      setIsDirty(false);
      setJustSaved(true);
      onSaved(world, closeAfter);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }

  if (locations.length === 0) {
    setError("At least one location is required.");
    return false;
  }

  const flushedWorldLore: LoreNode[] = loreNodes.map((lore) => {
    const pendingRaw = pendingWorldLoreTagDrafts[lore.id] || "";
    const pendingParts = pendingRaw
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const effectiveTags = normalizeTagList(lore.entity_tags || [], pendingParts);
    const nextCat = WORLD_LORE_CATEGORIES.includes(lore.category as WorldLoreCategory)
      ? (lore.category as WorldLoreCategory)
      : "faction";
    const cleanTs =
      nextCat === "history" && lore.event_timestamp?.trim()
        ? lore.event_timestamp.trim().slice(0, 64)
        : null;
    return {
      ...lore,
      title: lore.title.trim(),
      content: lore.content.trim(),
      category: nextCat,
      entity_tags: effectiveTags,
      event_timestamp: cleanTs,
      is_major_event: nextCat === "history" && Boolean(lore.is_major_event),
    };
  });

  for (let i = 0; i < flushedWorldLore.length; i++) {
    const item = flushedWorldLore[i];
    if (!item.title || !item.content || item.entity_tags.length === 0) {
      setActiveTab("codex");
      setCodexFocusRequest({
        loreId: item.id,
        nonce: ++focusNonceRef.current,
      });
      setError(
        `Codex entry #${i + 1} ("${
          item.title || "Untitled"
        }") must have a non-empty title, content, and at least 1 trigger keyword.`
      );
      return false;
    }
  }

  const sanitizedLocations: LocationNode[] = locations.map((loc) => ({
    ...loc,
    lore_nodes: (loc.lore_nodes ?? []).map((ln) => {
      const nextCat = LOCATION_LORE_CATEGORIES.includes(ln.category as LocationLoreCategory)
        ? (ln.category as LocationLoreCategory)
        : "rumor";
      return {
        ...ln,
        title: ln.title.trim(),
        content: ln.content.trim(),
        category: nextCat,
        entity_tags: normalizeTagList(ln.entity_tags || [], []),
        event_timestamp:
          nextCat === "history" && ln.event_timestamp?.trim()
            ? ln.event_timestamp.trim().slice(0, 64)
            : null,
        is_major_event: nextCat === "history" && Boolean(ln.is_major_event),
      };
    }),
    props: (loc.props ?? []).map((prop) => ({
      ...prop,
      name: (prop.name || "").trim(),
      note: (prop.note || "").trim(),
      flags: [...(prop.flags ?? [])],
    })),
  }));

  for (const loc of sanitizedLocations) {
    for (let i = 0; i < (loc.lore_nodes ?? []).length; i++) {
      const ln = loc.lore_nodes![i];
      if (!ln.title || !ln.content || ln.entity_tags.length === 0) {
        setActiveTab("map");
        setError(
          `Location "${loc.name}" Lore entry #${i + 1} ("${
            ln.title || "Untitled"
          }") must have a non-empty title, content, and at least 1 trigger keyword.`
        );
        return false;
      }
    }
    for (let i = 0; i < (loc.props ?? []).length; i++) {
      const prop = loc.props![i];
      if (!prop.name) {
        setActiveTab("map");
        setError(
          `Location "${loc.name}" Prop #${i + 1} must have a non-empty item name.`
        );
        return false;
      }
    }
  }

  const sanitizedContainers: LocationContainer[] = containers.map((cont) => ({
    ...cont,
    name: cont.name.trim(),
    description: cont.description.trim(),
    environmental_tags: normalizeTagList(cont.environmental_tags || [], []),
    lore_nodes:
      cont.depth === 1
        ? (cont.lore_nodes ?? []).map((ln) => {
            const nextCat = LOCATION_LORE_CATEGORIES.includes(
              ln.category as LocationLoreCategory
            )
              ? (ln.category as LocationLoreCategory)
              : "rumor";
            return {
              ...ln,
              title: ln.title.trim(),
              content: ln.content.trim(),
              category: nextCat,
              entity_tags: normalizeTagList(ln.entity_tags || [], []),
              event_timestamp:
                nextCat === "history" && ln.event_timestamp?.trim()
                  ? ln.event_timestamp.trim().slice(0, 64)
                  : null,
              is_major_event: false,
            };
          })
        : [],
  }));

  const containerErrors = validateContainersState(
    sanitizedContainers,
    sanitizedLocations
  );
  if (containerErrors.length > 0) {
    setActiveTab("map");
    setError(containerErrors[0]);
    return false;
  }

  const saveReach = computeUnreachableLocationIds(sanitizedLocations, edges);
  if (saveReach.starterError || saveReach.unreachableIds.length > 0) {
    setActiveTab("map");
    setError(
      saveReach.starterError ||
        `${saveReach.unreachableIds.length} unlinked location(s) must be bidirectionally connected to the Starting Location before saving.`
    );
    return false;
  }

  setLoreNodes(flushedWorldLore);
  setContainers(sanitizedContainers);
  setLocations(sanitizedLocations);
  setPendingWorldLoreTagDrafts({});

  setSaving(true);
  setError(null);
  const remainingUnsupported = filterRemainingUnsupportedFields(
    unsupportedFields,
    stagedUnsupportedDeletes
  );
  const payload = {
    name: name.trim() || world.name,
    global_rules: globalRules,
    containers: sanitizedContainers,
    locations: sanitizedLocations,
    edges,
    lore_nodes: flushedWorldLore,
  };
  try {
    const updated =
      mode === "wizard" && onCommitDraft
        ? await onCommitDraft(payload)
        : await api.updateWorld(activeWorldId, {
            ...payload,
            unsupported_fields: remainingUnsupported,
          });
    if (mode === "wizard") {
      setStagedUnsupportedDeletes(new Set());
      onSaved(updated, true);
      return true;
    }
    syncStateFromSavedWorld(updated);
    if (
      activeTab === "unsupported" &&
      Object.keys(updated.unsupported_fields ?? {}).length === 0
    ) {
      setActiveTab("base");
    }
    onSaved(updated, closeAfter);
    return true;
  } catch (err) {
    setError(String(err));
    return false;
  } finally {
    setSaving(false);
  }
}
