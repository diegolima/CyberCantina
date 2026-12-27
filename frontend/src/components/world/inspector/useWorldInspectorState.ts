import { useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../../../api";
import { useModalDialog } from "../../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../../hooks/useOverlayBackHandler";
import type {
  CodexReturnTarget,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LoreNode,
  MechanicsTopicId,
  WorldGlobalRules,
  WorldMediaItem,
  WorldRecord,
} from "../../../types";
import type {
  CodexFocusRequest,
  MapExternalFocusRequest,
  WorldTab,
} from "../../../types/appShell";
import {
  appendLegacyText,
  buildWorldUnsupportedFieldsState,
} from "../../../utils/unsupportedFields";
import { mapDraftToNodesAndEdges } from "../worldDraftMappers";
import {
  useWorldSheetDirtySnapshot,
  useWorldSheetSubEditor,
} from "./WorldSheetDirtyContext";
import { createWorldSheetDirtyRegistryStore } from "./worldSheetDirtyRegistry";
import {
  cloneWorldContainers,
  cloneWorldEdges,
  cloneWorldLocations,
  cloneWorldLoreNodes,
  computeWorldValidationCounts,
  createInitialWorldGlobalRules,
  saveWorldInspectorChanges,
  type WorldInspectorModalProps,
} from "./worldInspectorActions";

export function resolveWorldInspectorEscapeHandler(params: {
  activeTab: WorldTab;
  hasMapReturnContext: boolean;
  onReturnToCodex: () => void;
  onRequestClose: () => void;
}): () => void {
  return params.activeTab === "map" && params.hasMapReturnContext
    ? params.onReturnToCodex
    : params.onRequestClose;
}

export function useWorldInspectorState({
  world,
  onClose,
  onSaved,
  mode = "inspector",
  initialTab = "base",
  campaignWorldSettings,
  onSaveCampaignWorldSettings,
  onSaveCampaignWorldLore,
  onCommitDraft,
  campaignCharacters = [],
  characterRecords,
  activePersona = null,
  personaCharacterId = null,
  initialCodexFocus = null,
  onDirtyChange,
}: WorldInspectorModalProps) {
  const isCampaignMode = mode === "campaign";
  const [activeTab, setActiveTab] = useState<WorldTab>(() =>
    initialTab === "lore" ? "codex" : initialTab
  );
  const [name, setName] = useState(world.name);
  const [globalRules, setGlobalRules] = useState<WorldGlobalRules>(() =>
    createInitialWorldGlobalRules(world.global_rules)
  );
  const [campaignDescribeFirstVisit, setCampaignDescribeFirstVisit] = useState<boolean>(
    campaignWorldSettings?.describe_on_first_visit ??
      world.global_rules.describe_on_first_visit ??
      true
  );
  const [campaignAutoSpawnOnSearchCrit, setCampaignAutoSpawnOnSearchCrit] =
    useState<boolean>(
      campaignWorldSettings?.auto_spawn_props_on_search_crit ??
        world.global_rules.auto_spawn_props_on_search_crit ??
        false
    );
  const [campaignAutoExtractPartyRoutines, setCampaignAutoExtractPartyRoutines] =
    useState<boolean>(
      campaignWorldSettings?.auto_extract_party_routines ??
        world.global_rules.auto_extract_party_routines ??
        false
    );
  const [campaignAutoExtractAppointments, setCampaignAutoExtractAppointments] =
    useState<boolean>(
      campaignWorldSettings?.auto_extract_appointments ??
        world.global_rules.auto_extract_appointments ??
        false
    );
  const [campaignRemoteCommsEnabled, setCampaignRemoteCommsEnabled] =
    useState<boolean>(
      campaignWorldSettings?.remote_comms_enabled ??
        world.global_rules.remote_comms_enabled ??
        true
    );
  const [campaignRemoteCommsMedium, setCampaignRemoteCommsMedium] =
    useState<string>(
      campaignWorldSettings?.remote_comms_medium ??
        world.global_rules.remote_comms_medium ??
        ""
    );
  const [campaignUnlockLore, setCampaignUnlockLore] = useState<boolean>(
    Boolean(campaignWorldSettings?.unlock_lore)
  );
  const [savingGmToggle, setSavingGmToggle] = useState(false);
  const [campaignWorldLoreDirty, setCampaignWorldLoreDirty] = useState(false);
  const dirtyRegistry = useMemo(() => createWorldSheetDirtyRegistryStore(), []);
  const dirtySnapshot = useWorldSheetDirtySnapshot(dirtyRegistry);

  useWorldSheetSubEditor({
    id: "campaign-world-lore",
    tab: "codex",
    priority: 30,
    label: "World Codex Lore",
    missingHandlerError: "Unable to save world codex lore right now.",
    saveErrorFallback: "Unable to save world codex lore.",
    isDirty: isCampaignMode && campaignWorldLoreDirty,
    getSaveHandler: () =>
      onSaveCampaignWorldLore ? async () => ({ ok: true }) : null,
    enabled: isCampaignMode,
    store: dirtyRegistry,
  });
  const [mapReturnContext, setMapReturnContext] = useState<{
    fromTab: "codex";
    label: string;
  } | null>(null);

  const [containers, setContainers] = useState<LocationContainer[]>(() =>
    cloneWorldContainers(world.containers)
  );
  const [locations, setLocations] = useState<LocationNode[]>(() =>
    cloneWorldLocations(world.locations)
  );
  const [edges, setEdges] = useState<LocationEdge[]>(() =>
    cloneWorldEdges(world.edges)
  );
  const [loreNodes, setLoreNodes] = useState<LoreNode[]>(() =>
    cloneWorldLoreNodes(world.lore_nodes)
  );
  const [pendingWorldLoreTagDrafts, setPendingWorldLoreTagDrafts] = useState<
    Record<string, string>
  >({});

  useEffect(() => {
    if (isCampaignMode) {
      setCampaignUnlockLore(Boolean(campaignWorldSettings?.unlock_lore));
      setCampaignDescribeFirstVisit(
        campaignWorldSettings?.describe_on_first_visit ??
          world.global_rules.describe_on_first_visit ??
          true
      );
      setCampaignAutoSpawnOnSearchCrit(
        campaignWorldSettings?.auto_spawn_props_on_search_crit ??
          world.global_rules.auto_spawn_props_on_search_crit ??
          false
      );
      setCampaignAutoExtractPartyRoutines(
        campaignWorldSettings?.auto_extract_party_routines ??
          world.global_rules.auto_extract_party_routines ??
          false
      );
      setCampaignAutoExtractAppointments(
        campaignWorldSettings?.auto_extract_appointments ??
          world.global_rules.auto_extract_appointments ??
          false
      );
      setCampaignRemoteCommsEnabled(
        campaignWorldSettings?.remote_comms_enabled ??
          world.global_rules.remote_comms_enabled ??
          true
      );
      setCampaignRemoteCommsMedium(
        campaignWorldSettings?.remote_comms_medium ??
          world.global_rules.remote_comms_medium ??
          ""
      );
    }
  }, [
    isCampaignMode,
    campaignWorldSettings?.unlock_lore,
    campaignWorldSettings?.describe_on_first_visit,
    campaignWorldSettings?.auto_spawn_props_on_search_crit,
    campaignWorldSettings?.auto_extract_party_routines,
    campaignWorldSettings?.auto_extract_appointments,
    campaignWorldSettings?.remote_comms_enabled,
    campaignWorldSettings?.remote_comms_medium,
    world.global_rules.describe_on_first_visit,
    world.global_rules.auto_spawn_props_on_search_crit,
    world.global_rules.auto_extract_party_routines,
    world.global_rules.auto_extract_appointments,
    world.global_rules.remote_comms_enabled,
    world.global_rules.remote_comms_medium,
  ]);

  useEffect(() => {
    if (isCampaignMode && !campaignWorldLoreDirty) {
      setLoreNodes(cloneWorldLoreNodes(world.lore_nodes));
    }
  }, [isCampaignMode, world.lore_nodes, campaignWorldLoreDirty]);

  const [activeWorldId, setActiveWorldId] = useState(world.id);
  const [media, setMedia] = useState<WorldMediaItem[]>(() => [...(world.media ?? [])]);
  const [bundledCastCount, setBundledCastCount] = useState<number>(
    world.bundled_cast_count ?? 0
  );

  useEffect(() => {
    setBundledCastCount(world.bundled_cast_count ?? 0);
  }, [world.id, world.bundled_cast_count]);
  const [isDirty, setIsDirty] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exportingWorld, setExportingWorld] = useState(false);
  const [showExportDialog, setShowExportDialog] = useState(false);
  const [exportIncludeChars, setExportIncludeChars] = useState(true);
  const [exportIncludeMedia, setExportIncludeMedia] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const focusNonceRef = useRef(initialCodexFocus?.nonce ?? 0);
  const [codexFocusRequest, setCodexFocusRequest] =
    useState<CodexFocusRequest | null>(() => initialCodexFocus ?? null);

  const prevInitialTabRef = useRef<WorldTab | "lore">(initialTab);
  useEffect(() => {
    if (prevInitialTabRef.current === initialTab) return;
    prevInitialTabRef.current = initialTab;
    setActiveTab(initialTab === "lore" ? "codex" : initialTab);
  }, [initialTab]);

  useEffect(() => {
    if (!initialCodexFocus) return;
    focusNonceRef.current = Math.max(focusNonceRef.current, initialCodexFocus.nonce);
    setCodexFocusRequest(initialCodexFocus);
    setActiveTab("codex");
  }, [initialCodexFocus]);

  const handleOpenInternalMechanicsHelp = (
    topicId: MechanicsTopicId,
    returnTarget: CodexReturnTarget
  ) => {
    setMapReturnContext(null);
    setCodexFocusRequest({
      kind: "mechanics",
      topicId,
      returnTarget,
      nonce: ++focusNonceRef.current,
    });
    setActiveTab("codex");
  };

  const characterNameMap = useMemo(() => {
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
    return map;
  }, [characterRecords, campaignCharacters, activePersona?.name, personaCharacterId]);
  const [externalMapFocus, setExternalMapFocus] =
    useState<MapExternalFocusRequest | null>(null);

  const effectiveContainers = isCampaignMode ? world.containers ?? [] : containers;
  const effectiveLocations = isCampaignMode ? world.locations : locations;
  const effectiveEdges = isCampaignMode ? world.edges : edges;
  const effectiveLoreNodes =
    isCampaignMode && !campaignUnlockLore ? world.lore_nodes : loreNodes;

  const handleSelectTab = (tab: WorldTab) => {
    if (tab !== "map") {
      setMapReturnContext(null);
    }
    setActiveTab(tab);
  };

  const handleReturnToCodex = () => {
    setMapReturnContext(null);
    setActiveTab("codex");
  };

  const handleOpenOnMapFromCodex = (kind: "location" | "container", id: string) => {
    const label =
      kind === "container"
        ? effectiveContainers.find((c) => c.id === id)?.name || "Container"
        : effectiveLocations.find((l) => l.id === id)?.name || "Location";
    setMapReturnContext({ fromTab: "codex", label });
    setExternalMapFocus({
      kind,
      id,
      nonce: ++focusNonceRef.current,
    });
    setActiveTab("map");
  };

  const handleFocusCharacterOnMapFromCodex = (
    req: import("../../../types").MapExternalFocusIntent
  ) => {
    const highlightCharId =
      "highlightCharacterId" in req ? req.highlightCharacterId : undefined;
    const charName = highlightCharId ? characterNameMap[highlightCharId] : undefined;
    const locName =
      req.kind !== "transit"
        ? req.kind === "container"
          ? effectiveContainers.find((c) => c.id === req.id)?.name
          : effectiveLocations.find((l) => l.id === req.id)?.name
        : undefined;
    setMapReturnContext({
      fromTab: "codex",
      label: charName || locName || "Character",
    });
    setExternalMapFocus({
      ...req,
      nonce: ++focusNonceRef.current,
    });
    setActiveTab("map");
  };

  const unsupportedFields = useMemo(
    () => buildWorldUnsupportedFieldsState(world),
    [world]
  );
  const unsupportedKeysCount = Object.keys(unsupportedFields).length;
  const [stagedUnsupportedDeletes, setStagedUnsupportedDeletes] = useState<Set<string>>(
    () => new Set()
  );

  const markDirty = () => {
    if (!isDirty) setIsDirty(true);
    if (justSaved) setJustSaved(false);
  };

  const handleStageUnsupportedDelete = (key: string) => {
    if (isCampaignMode) return;
    setStagedUnsupportedDeletes((prev) => {
      const next = new Set(prev);
      next.add(key);
      return next;
    });
    markDirty();
  };

  const handleUndoUnsupportedDelete = (key: string) => {
    if (isCampaignMode) return;
    setStagedUnsupportedDeletes((prev) => {
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
    markDirty();
  };

  const handleMigrateWorldRuleText = (
    key: string,
    targetField: "tone" | "tech_or_magic_rules",
    text: string,
    deleteAfter: boolean
  ) => {
    if (isCampaignMode) return;
    setGlobalRules((prev) => ({
      ...prev,
      [targetField]: appendLegacyText(prev[targetField] || "", text),
    }));
    if (deleteAfter) {
      setStagedUnsupportedDeletes((prev) => {
        const next = new Set(prev);
        next.add(key);
        return next;
      });
    }
    markDirty();
  };

  const handleExportWorld = async () => {
    setExportingWorld(true);
    try {
      await api.exportWorld(activeWorldId, exportIncludeChars, exportIncludeMedia);
      setShowExportDialog(false);
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : typeof err === "object" &&
              err !== null &&
              "message" in err &&
              typeof (err as { message?: unknown }).message === "string"
            ? (err as { message: string }).message
            : null;
      setError(msg || String(err));
    } finally {
      setExportingWorld(false);
    }
  };

  const handleWorldMediaMutated = (
    updated: WorldRecord,
    deletedMediaId?: string
  ) => {
    setActiveWorldId(updated.id);
    setMedia([...(updated.media ?? [])]);
    setBundledCastCount(updated.bundled_cast_count ?? 0);
    if (deletedMediaId || updated.id !== activeWorldId) {
      setContainers((prev) =>
        prev.map((c) => {
          const cleared = deletedMediaId && c.image_media_id === deletedMediaId;
          return {
            ...c,
            world_id: updated.id,
            image_media_id: cleared ? null : c.image_media_id,
            image_url: cleared ? null : c.image_url,
            image_label: cleared ? null : c.image_label,
          };
        })
      );
      setLocations((prev) =>
        prev.map((l) => {
          const cleared = deletedMediaId && l.image_media_id === deletedMediaId;
          return {
            ...l,
            world_id: updated.id,
            image_media_id: cleared ? null : l.image_media_id,
            image_url: cleared ? null : l.image_url,
            image_label: cleared ? null : l.image_label,
          };
        })
      );
      setEdges((prev) => prev.map((e) => ({ ...e, world_id: updated.id })));
      setLoreNodes((prev) => prev.map((ln) => ({ ...ln, world_id: updated.id })));
    }
    onSaved(updated, false);
  };

  const [showReimagineModal, setShowReimagineModal] = useState(false);
  const [reimagineDescription, setReimagineDescription] = useState("");
  const [reimagineCount, setReimagineCount] = useState(
    Math.max(3, Math.min(8, locations.length || 4))
  );
  const [reimagining, setReimagining] = useState(false);
  const [reimagineError, setReimagineError] = useState<string | null>(null);

  const effectiveIsDirty =
    mode === "wizard"
      ? true
      : isCampaignMode
      ? isDirty || dirtySnapshot.hasAnyDirty
      : isDirty;

  useEffect(() => {
    if (effectiveIsDirty && justSaved) {
      setJustSaved(false);
    }
  }, [effectiveIsDirty, justSaved]);

  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;
  useEffect(() => {
    onDirtyChangeRef.current?.(effectiveIsDirty);
  }, [effectiveIsDirty]);
  useEffect(() => () => {
    onDirtyChangeRef.current?.(false);
  }, []);

  const hasMapReturn = activeTab === "map" && Boolean(mapReturnContext);
  useOverlayBackHandler({
    id: "world-sheet-map-return",
    isOpen: hasMapReturn,
    priority: 10,
    onClose: handleReturnToCodex,
  });

  const { requestClose } = useOverlayBackHandler({
    id:
      mode === "wizard"
        ? "world-wizard-draft"
        : isCampaignMode
        ? "campaign-world-sheet"
        : "world-inspector",
    isOpen: true,
    isDirty: effectiveIsDirty,
    onClose,
    guard: {
      title:
        mode === "wizard"
          ? "Discard unsaved world draft?"
          : "Discard unsaved world changes?",
      message:
        mode === "wizard"
          ? "You have an unsaved world draft. Discard it and return?"
          : "You have unsaved edits to this world. Discard them and close?",
      confirmLabel: "Discard",
      cancelLabel: "Stay",
    },
  });

  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose: resolveWorldInspectorEscapeHandler({
      activeTab,
      hasMapReturnContext: Boolean(mapReturnContext),
      onReturnToCodex: handleReturnToCodex,
      onRequestClose: requestClose,
    }),
    disableEscape: showExportDialog || showReimagineModal || saving,
    allowCompanion: true,
    dialogRef,
  });

  useOverlayBackHandler({
    id: "world-export-dialog",
    isOpen: showExportDialog,
    priority: 15,
    onClose: () => {
      if (!exportingWorld) setShowExportDialog(false);
    },
  });

  useOverlayBackHandler({
    id: "world-reimagine-modal",
    isOpen: showReimagineModal,
    priority: 15,
    onClose: () => {
      if (!reimagining) setShowReimagineModal(false);
    },
  });

  const handleExecuteReimagine = async () => {
    if (!reimagineDescription.trim()) return;
    setReimagining(true);
    setReimagineError(null);
    try {
      const mapDraft = await api.reimagineWorldMap({
        world_name: name,
        global_rules: globalRules,
        map_description: reimagineDescription.trim(),
        location_count: reimagineCount,
      });
      const { locations: newLocs, edges: newEdges } = mapDraftToNodesAndEdges(
        mapDraft,
        world.id
      );
      setLocations(newLocs);
      setEdges(newEdges);
      markDirty();
      setShowReimagineModal(false);
      setReimagineDescription("");
    } catch (err) {
      setReimagineError(String(err));
    } finally {
      setReimagining(false);
    }
  };

  const validationCounts = computeWorldValidationCounts({
    locations,
    edges,
    containers,
    effectiveLocations,
    effectiveLoreNodes,
    pendingWorldLoreTagDrafts,
  });

  const syncStateFromSavedWorld = (updated: WorldRecord) => {
    setActiveWorldId(updated.id);
    setName(updated.name);
    setGlobalRules(createInitialWorldGlobalRules(updated.global_rules));
    setContainers(cloneWorldContainers(updated.containers));
    setLocations(cloneWorldLocations(updated.locations));
    setEdges(cloneWorldEdges(updated.edges));
    setLoreNodes(cloneWorldLoreNodes(updated.lore_nodes));
    setMedia([...(updated.media ?? [])]);
    setBundledCastCount(updated.bundled_cast_count ?? 0);
    setPendingWorldLoreTagDrafts({});
    setStagedUnsupportedDeletes(new Set());
    setIsDirty(false);
    setJustSaved(true);
  };

  const handleSave = (options?: { closeAfter?: boolean }): Promise<boolean> =>
    saveWorldInspectorChanges({
      closeAfter: options?.closeAfter ?? mode === "wizard",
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
      campaignAutoExtractAppointments,
      campaignRemoteCommsEnabled,
      campaignRemoteCommsMedium,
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
    });

  const handleToggleUnlockLore = async (nextVal: boolean) => {
    if (!isCampaignMode) return;
    setCampaignUnlockLore(nextVal);
    if (!nextVal) {
      dirtyRegistry.setDirty("campaign-world-lore", false);
      setCampaignWorldLoreDirty(false);
      setLoreNodes(cloneWorldLoreNodes(world.lore_nodes));
    }
    if (onSaveCampaignWorldSettings) {
      setSavingGmToggle(true);
      setError(null);
      try {
        await onSaveCampaignWorldSettings({
          describe_on_first_visit: campaignDescribeFirstVisit,
          unlock_lore: nextVal,
          auto_spawn_props_on_search_crit: campaignAutoSpawnOnSearchCrit,
          auto_extract_party_routines: campaignAutoExtractPartyRoutines,
          auto_extract_appointments: campaignAutoExtractAppointments,
          remote_comms_enabled: campaignRemoteCommsEnabled,
          remote_comms_medium: campaignRemoteCommsMedium.trim().slice(0, 60),
        });
      } catch (err) {
        setCampaignUnlockLore(!nextVal);
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setSavingGmToggle(false);
      }
    } else {
      markDirty();
    }
  };

  return {
    isCampaignMode,
    dialogRef,
    titleId,
    activeTab,
    setActiveTab,
    name,
    setName,
    globalRules,
    setGlobalRules,
    campaignDescribeFirstVisit,
    setCampaignDescribeFirstVisit,
    campaignAutoSpawnOnSearchCrit,
    setCampaignAutoSpawnOnSearchCrit,
    campaignAutoExtractPartyRoutines,
    setCampaignAutoExtractPartyRoutines,
    campaignAutoExtractAppointments,
    setCampaignAutoExtractAppointments,
    campaignRemoteCommsEnabled,
    setCampaignRemoteCommsEnabled,
    campaignRemoteCommsMedium,
    setCampaignRemoteCommsMedium,
    campaignUnlockLore,
    savingGmToggle,
    dirtyRegistry,
    dirtySnapshot,
    setCampaignWorldLoreDirty,
    mapReturnContext,
    handleSelectTab,
    handleReturnToCodex,
    handleOpenOnMapFromCodex,
    handleFocusCharacterOnMapFromCodex,
    containers,
    setContainers,
    locations,
    setLocations,
    edges,
    setEdges,
    loreNodes,
    setLoreNodes,
    pendingWorldLoreTagDrafts,
    setPendingWorldLoreTagDrafts,
    activeWorldId,
    media,
    bundledCastCount,
    isDirty,
    effectiveIsDirty,
    justSaved,
    saving,
    exportingWorld,
    showExportDialog,
    setShowExportDialog,
    exportIncludeChars,
    setExportIncludeChars,
    exportIncludeMedia,
    setExportIncludeMedia,
    error,
    focusNonceRef,
    codexFocusRequest,
    characterNameMap,
    externalMapFocus,
    setExternalMapFocus,
    effectiveContainers,
    effectiveLocations,
    effectiveEdges,
    effectiveLoreNodes,
    unsupportedFields,
    unsupportedKeysCount,
    stagedUnsupportedDeletes,
    showReimagineModal,
    setShowReimagineModal,
    reimagineDescription,
    setReimagineDescription,
    reimagineCount,
    setReimagineCount,
    reimagining,
    reimagineError,
    ...validationCounts,
    requestClose,
    markDirty,
    handleOpenInternalMechanicsHelp,
    handleStageUnsupportedDelete,
    handleUndoUnsupportedDelete,
    handleMigrateWorldRuleText,
    handleExportWorld,
    handleWorldMediaMutated,
    handleExecuteReimagine,
    handleSave,
    handleToggleUnlockLore,
  };
}
