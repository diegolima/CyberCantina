import type React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import type {
  CodexReturnTarget,
  LoreNode,
  MechanicsSubcategoryId,
  MechanicsTopicId,
  WorldLoreCategory,
} from "../../../types";
import type { CodexCharacterSubtab, CodexFocusRequest } from "../../../types/appShell";
import { isEditableKeyboardTarget } from "../../map/mapGeometry";
import {
  flushWorldLoreTags,
  getCodexSectionForCategory,
  getCodexSectionMeta,
  getLoreDisplayTitle,
  isEditableCodexSection,
  type CodexSectionId,
  type EditableCodexSectionId,
} from "../codexHelpers";
import {
  DEFAULT_MECHANICS_SUBCATEGORY_ID,
  DEFAULT_MECHANICS_TOPIC_ID,
  extractMechanicsTopicIdFromKey,
  getMechanicsArticle,
} from "../mechanics/mechanicsHelpers";
import {
  useOptionalWorldSheetDirtyRegistry,
  useWorldSheetDirtySnapshot,
} from "../inspector/WorldSheetDirtyContext";
import {
  resolveExternalFocusEntryKey,
  shouldGuardCodexNavigation,
} from "./codexLeaveGuard";
import { useWorldCodexData, type WorldCodexTabProps } from "./useWorldCodexData";

export interface CodexLightboxImageState {
  url: string;
  label: string;
  videoUrl?: string | null;
  videoMimeType?: string | null;
}

export interface ReclassifiedNoticeState {
  loreId: string;
  fromSectionLabel: string;
  toSectionLabel: string;
  previousCategory: WorldLoreCategory;
}

export function useWorldCodexState(props: WorldCodexTabProps) {
  const {
    worldId,
    isCampaignMode,
    loreNodes,
    locations,
    containers,
    pendingWorldLoreTagDrafts,
    externalFocusRequest,
    initialSection = null,
    initialGlobalQuery = "",
    initialExpandedContainerIds,
    initialMobilePane,
    onUpdateLoreNodes,
    onUpdatePendingTagDrafts,
    onMarkDirty,
    onReturnToWorldTab,
    onReturnToStoryMajorEvents,
  } = props;

  const collectAncestorContainerIds = (locId: string): string[] => {
    const loc = locations.find((l) => l.id === locId);
    if (!loc?.container_id) return [];
    const byId = new Map(containers.map((c) => [c.id, c]));
    const ancestors: string[] = [];
    let cur: string | null | undefined = loc.container_id;
    const seen = new Set<string>();
    while (cur && !seen.has(cur)) {
      seen.add(cur);
      ancestors.push(cur);
      cur = byId.get(cur)?.parent_container_id ?? null;
    }
    return ancestors;
  };

  const [activeSection, setActiveSection] = useState<CodexSectionId | null>(() => {
    if (
      externalFocusRequest?.kind === "character" ||
      externalFocusRequest?.kind === "persona"
    ) {
      return "major_characters";
    }
    if (externalFocusRequest?.kind === "mechanics") {
      return "mechanics";
    }
    if (externalFocusRequest?.kind === "location") {
      return "locations";
    }
    if (externalFocusRequest && "loreId" in externalFocusRequest && externalFocusRequest.loreId) {
      const target = loreNodes.find((ln) => ln.id === externalFocusRequest.loreId);
      if (target) return getCodexSectionForCategory(target.category);
    }
    return initialSection;
  });

  const [globalQuery, setGlobalQuery] = useState(initialGlobalQuery);
  const [categoryQuery, setCategoryQuery] = useState("");
  const [selectedEntryKey, setSelectedEntryKey] = useState<string | null>(() => {
    if (externalFocusRequest?.kind === "character") {
      return `character:${externalFocusRequest.characterId}`;
    }
    if (externalFocusRequest?.kind === "persona") {
      return `persona:${externalFocusRequest.personaId}`;
    }
    if (externalFocusRequest?.kind === "mechanics") {
      return `mechanics:${externalFocusRequest.topicId}`;
    }
    if (externalFocusRequest?.kind === "location") {
      return `location:${externalFocusRequest.locationId}`;
    }
    if (externalFocusRequest && "loreId" in externalFocusRequest && externalFocusRequest.loreId) {
      return externalFocusRequest.loreId;
    }
    if (initialSection === "mechanics") {
      return `mechanics:${DEFAULT_MECHANICS_TOPIC_ID}`;
    }
    return null;
  });

  const [charFocusTarget, setCharFocusTarget] = useState<{
    characterId: string;
    subtab: CodexCharacterSubtab;
    nonce: number;
  } | null>(() =>
    externalFocusRequest?.kind === "character"
      ? {
          characterId: externalFocusRequest.characterId,
          subtab: externalFocusRequest.initialSubtab ?? "bio",
          nonce: externalFocusRequest.nonce,
        }
      : null
  );

  const [expandedContainerIds, setExpandedContainerIds] = useState<Set<string>>(() => {
    const base = new Set(initialExpandedContainerIds ?? []);
    if (externalFocusRequest?.kind === "location") {
      for (const cid of collectAncestorContainerIds(externalFocusRequest.locationId)) {
        base.add(cid);
      }
    }
    return base;
  });
  const [expandedMechanicsSubcats, setExpandedMechanicsSubcats] = useState<
    Set<MechanicsSubcategoryId>
  >(() => {
    const initialSubcat =
      externalFocusRequest?.kind === "mechanics"
        ? getMechanicsArticle(externalFocusRequest.topicId)?.subcategoryId ??
          DEFAULT_MECHANICS_SUBCATEGORY_ID
        : DEFAULT_MECHANICS_SUBCATEGORY_ID;
    return new Set([initialSubcat]);
  });
  const [codexReturnTarget, setCodexReturnTarget] =
    useState<CodexReturnTarget | null>(() =>
      externalFocusRequest && "returnTarget" in externalFocusRequest
        ? externalFocusRequest.returnTarget ?? null
        : null
    );
  const [highlightedLoreId, setHighlightedLoreId] = useState<string | null>(() =>
    externalFocusRequest?.kind === "location" ? externalFocusRequest.loreId ?? null : null
  );
  const [mobilePane, setMobilePane] = useState<"list" | "detail">(
    () => initialMobilePane ?? (externalFocusRequest ? "detail" : "list")
  );
  const [mobileTopicsSheetOpen, setMobileTopicsSheetOpen] = useState(false);
  const internalReturnNonceRef = useRef(0);
  const [frozenOrderIds, setFrozenOrderIds] = useState<string[] | null>(null);
  const [reclassifiedNotice, setReclassifiedNotice] =
    useState<ReclassifiedNoticeState | null>(null);
  const [artifactUnlinkNotice, setArtifactUnlinkNotice] = useState<string | null>(null);
  const [lightboxImage, setLightboxImage] =
    useState<CodexLightboxImageState | null>(null);

  const globalSearchInputRef = useRef<HTMLInputElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const duplicateSeqRef = useRef(0);
  const shouldFocusTitleRef = useRef(false);
  const shouldFocusGlobalSearchRef = useRef(false);

  const data = useWorldCodexData({
    props,
    activeSection,
    globalQuery,
    categoryQuery,
    selectedEntryKey,
    expandedContainerIds,
    expandedMechanicsSubcats,
    frozenOrderIds,
  });

  const collectAncestorsRef = useRef(collectAncestorContainerIds);
  collectAncestorsRef.current = collectAncestorContainerIds;

  const dirtyRegistry = useOptionalWorldSheetDirtyRegistry();
  const dirtySnapshot = useWorldSheetDirtySnapshot(dirtyRegistry);
  const hasUnsavedCodexEditor = dirtySnapshot.isDirty("codex-schedule");
  const [pendingCodexNav, setPendingCodexNav] = useState<(() => void) | null>(null);
  const [scheduleDiscardEpoch, setScheduleDiscardEpoch] = useState(0);

  const hasUnsavedCodexEditorRef = useRef(hasUnsavedCodexEditor);
  hasUnsavedCodexEditorRef.current = hasUnsavedCodexEditor;
  const selectedEntryKeyRef = useRef(selectedEntryKey);
  selectedEntryKeyRef.current = selectedEntryKey;
  const lastHandledExternalFocusRef = useRef<CodexFocusRequest | null>(null);

  const guardCodexNavigation = useCallback(
    (
      options: { nextEntryKey: string | null; leavingTwoPane?: boolean },
      apply: () => void
    ) => {
      if (
        shouldGuardCodexNavigation({
          hasUnsavedCodexEditor,
          currentEntryKey: selectedEntryKey,
          nextEntryKey: options.nextEntryKey,
          leavingTwoPane: options.leavingTwoPane,
        })
      ) {
        setPendingCodexNav(() => apply);
        return;
      }
      apply();
    },
    [hasUnsavedCodexEditor, selectedEntryKey]
  );

  const confirmPendingCodexNav = useCallback(() => {
    const action = pendingCodexNav;
    if (!action) return;
    setPendingCodexNav(null);
    dirtyRegistry?.setDirty("codex-schedule", false);
    setScheduleDiscardEpoch((n) => n + 1);
    action();
  }, [dirtyRegistry, pendingCodexNav]);

  const cancelPendingCodexNav = useCallback(() => {
    setPendingCodexNav(null);
  }, []);

  const resetTransientNoticesAndQueries = (options?: {
    preserveReturnTarget?: boolean;
    preserveHighlightedLore?: boolean;
    preserveCharFocus?: boolean;
  }) => {
    setGlobalQuery("");
    setCategoryQuery("");
    setFrozenOrderIds(null);
    setReclassifiedNotice(null);
    setArtifactUnlinkNotice(null);
    setMobileTopicsSheetOpen(false);
    if (!options?.preserveCharFocus) setCharFocusTarget(null);
    if (!options?.preserveReturnTarget) setCodexReturnTarget(null);
    if (!options?.preserveHighlightedLore) setHighlightedLoreId(null);
  };

  // Handle external validation / right-pane focus jumps
  useEffect(() => {
    if (!externalFocusRequest) return;
    if (lastHandledExternalFocusRef.current === externalFocusRequest) {
      return;
    }

    const nextEntryKey = resolveExternalFocusEntryKey(
      externalFocusRequest,
      loreNodes
    );
    if (!nextEntryKey) return;

    lastHandledExternalFocusRef.current = externalFocusRequest;

    const applyExternalFocus = () => {
      if (externalFocusRequest.kind === "character") {
        resetTransientNoticesAndQueries({ preserveCharFocus: true });
        setActiveSection("major_characters");
        setSelectedEntryKey(nextEntryKey);
        setMobilePane("detail");
        setCharFocusTarget({
          characterId: externalFocusRequest.characterId,
          subtab: externalFocusRequest.initialSubtab ?? "bio",
          nonce: externalFocusRequest.nonce,
        });
        return;
      }
      if (externalFocusRequest.kind === "persona") {
        resetTransientNoticesAndQueries();
        setActiveSection("major_characters");
        setSelectedEntryKey(nextEntryKey);
        setMobilePane("detail");
        return;
      }
      if (externalFocusRequest.kind === "mechanics") {
        const targetArticle = getMechanicsArticle(externalFocusRequest.topicId);
        const targetSubcat =
          targetArticle?.subcategoryId ?? DEFAULT_MECHANICS_SUBCATEGORY_ID;
        resetTransientNoticesAndQueries({ preserveReturnTarget: true });
        setActiveSection("mechanics");
        setExpandedMechanicsSubcats((prev) => new Set([...prev, targetSubcat]));
        setSelectedEntryKey(nextEntryKey);
        setMobilePane("detail");
        setCodexReturnTarget(externalFocusRequest.returnTarget ?? null);
        return;
      }
      if (externalFocusRequest.kind === "location") {
        resetTransientNoticesAndQueries({
          preserveReturnTarget: true,
          preserveHighlightedLore: true,
        });
        setActiveSection("locations");
        const ancestors = collectAncestorsRef.current(externalFocusRequest.locationId);
        if (ancestors.length > 0) {
          setExpandedContainerIds((prev) => new Set([...prev, ...ancestors]));
        }
        setSelectedEntryKey(nextEntryKey);
        setHighlightedLoreId(externalFocusRequest.loreId ?? null);
        setCodexReturnTarget(externalFocusRequest.returnTarget ?? null);
        setMobilePane("detail");
        return;
      }
      const target = loreNodes.find((ln) => ln.id === nextEntryKey);
      if (!target) return;
      const secId = getCodexSectionForCategory(target.category);
      resetTransientNoticesAndQueries({ preserveReturnTarget: true });
      setReclassifiedNotice(null);
      setCodexReturnTarget(externalFocusRequest.returnTarget ?? null);
      setActiveSection(secId);
      setSelectedEntryKey(nextEntryKey);
      setMobilePane("detail");
      setTimeout(() => titleInputRef.current?.focus(), 40);
    };

    if (
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: hasUnsavedCodexEditorRef.current,
        currentEntryKey: selectedEntryKeyRef.current,
        nextEntryKey,
      })
    ) {
      setPendingCodexNav(() => applyExternalFocus);
      return;
    }
    applyExternalFocus();
  }, [externalFocusRequest, loreNodes]);

  useEffect(() => {
    if (!mobileTopicsSheetOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setMobileTopicsSheetOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [mobileTopicsSheetOpen]);

  useEffect(() => {
    if (shouldFocusGlobalSearchRef.current && activeSection === null) {
      shouldFocusGlobalSearchRef.current = false;
      setTimeout(() => {
        globalSearchInputRef.current?.focus();
      }, 20);
    }
  }, [activeSection]);

  useEffect(() => {
    if (shouldFocusTitleRef.current) {
      shouldFocusTitleRef.current = false;
      setTimeout(() => {
        titleInputRef.current?.focus();
      }, 30);
    }
  }, [selectedEntryKey, activeSection]);

  useEffect(() => {
    if (!data.isTwoPaneMode || hasUnsavedCodexEditor) return;
    if (activeSection === "mechanics") {
      if (categoryQuery.trim()) {
        if (data.visibleRowKeys.length === 0) {
          if (selectedEntryKey !== null) setSelectedEntryKey(null);
        } else if (!selectedEntryKey || !data.visibleRowKeys.includes(selectedEntryKey)) {
          setSelectedEntryKey(data.visibleRowKeys[0]);
        }
      } else if (!selectedEntryKey || !extractMechanicsTopicIdFromKey(selectedEntryKey)) {
        setSelectedEntryKey(`mechanics:${DEFAULT_MECHANICS_TOPIC_ID}`);
      }
      return;
    }
    if (data.visibleRowKeys.length === 0) {
      if (selectedEntryKey !== null) setSelectedEntryKey(null);
      return;
    }
    if (!selectedEntryKey || !data.visibleRowKeys.includes(selectedEntryKey)) {
      setSelectedEntryKey(data.visibleRowKeys[0]);
    }
  }, [
    data.isTwoPaneMode,
    hasUnsavedCodexEditor,
    activeSection,
    categoryQuery,
    data.visibleRowKeys,
    selectedEntryKey,
  ]);

  const selectEntryForDetail = (key: string, beforeSelect?: () => void) => {
    guardCodexNavigation({ nextEntryKey: key }, () => {
      beforeSelect?.();
      setSelectedEntryKey(key);
      setMobilePane("detail");
      setMobileTopicsSheetOpen(false);
    });
  };

  const handleOpenSection = (secId: CodexSectionId) => {
    const meta = getCodexSectionMeta(secId);
    if (meta.campaignOnly && !isCampaignMode) return;
    if (secId === activeSection && !globalQuery.trim() && !categoryQuery.trim()) {
      return;
    }
    const nextEntryKey =
      secId === "mechanics" ? `mechanics:${DEFAULT_MECHANICS_TOPIC_ID}` : null;
    guardCodexNavigation(
      {
        nextEntryKey,
        leavingTwoPane: activeSection !== null && secId !== activeSection,
      },
      () => {
        resetTransientNoticesAndQueries();
        setMobilePane("list");
        setActiveSection(secId);
        if (secId === "mechanics") {
          setExpandedMechanicsSubcats((prev) =>
            prev.size > 0 ? prev : new Set([DEFAULT_MECHANICS_SUBCATEGORY_ID])
          );
          setSelectedEntryKey(`mechanics:${DEFAULT_MECHANICS_TOPIC_ID}`);
        } else {
          setSelectedEntryKey(null);
        }
      }
    );
  };

  const handleOpenMechanicsTopic = (
    topicId: MechanicsTopicId,
    returnTarget?: CodexReturnTarget | null
  ) => {
    const article = getMechanicsArticle(topicId);
    const subcatId = article?.subcategoryId ?? DEFAULT_MECHANICS_SUBCATEGORY_ID;
    const nextEntryKey = `mechanics:${article?.id ?? DEFAULT_MECHANICS_TOPIC_ID}`;
    guardCodexNavigation({ nextEntryKey }, () => {
      resetTransientNoticesAndQueries({
        preserveReturnTarget: returnTarget === undefined,
        preserveHighlightedLore: true,
      });
      setMobilePane("detail");
      setActiveSection("mechanics");
      setExpandedMechanicsSubcats((prev) => new Set([...prev, subcatId]));
      setSelectedEntryKey(nextEntryKey);
      if (returnTarget !== undefined) {
        setCodexReturnTarget(returnTarget);
      }
    });
  };

  const handleReturnFromMechanics = () => {
    const target = codexReturnTarget;
    if (!target) return;
    setCodexReturnTarget(null);
    setHighlightedLoreId(null);
    setMobileTopicsSheetOpen(false);
    if (target.kind === "story_major_events") {
      onReturnToStoryMajorEvents?.();
      return;
    }
    if (target.kind === "character") {
      setGlobalQuery("");
      setCategoryQuery("");
      setActiveSection("major_characters");
      setSelectedEntryKey(`character:${target.characterId}`);
      setMobilePane("detail");
      setCharFocusTarget({
        characterId: target.characterId,
        subtab: target.subtab,
        nonce: ++internalReturnNonceRef.current,
      });
      return;
    }
    if (target.kind === "persona") {
      setGlobalQuery("");
      setCategoryQuery("");
      setActiveSection("major_characters");
      setSelectedEntryKey(`persona:${target.personaId}`);
      setMobilePane("detail");
      return;
    }
    onReturnToWorldTab?.(target.tab);
  };

  const handleBackToHub = () => {
    guardCodexNavigation({ nextEntryKey: null, leavingTwoPane: true }, () => {
      setActiveSection(null);
      resetTransientNoticesAndQueries();
      setMobilePane("list");
      setSelectedEntryKey(null);
    });
  };

  const handleGlobalQueryChange = (nextQuery: string) => {
    const leavingCharacterView =
      globalQuery.trim().length > 0 &&
      nextQuery.trim().length === 0 &&
      activeSection !== "major_characters";
    guardCodexNavigation(
      {
        nextEntryKey: leavingCharacterView ? null : selectedEntryKey,
        leavingTwoPane: leavingCharacterView,
      },
      () => {
        setFrozenOrderIds(null);
        setGlobalQuery(nextQuery);
      }
    );
  };

  const handleClearGlobalSearch = () => {
    handleGlobalQueryChange("");
  };

  const handleSearchAllFromCategory = (transfer: string) => {
    guardCodexNavigation(
      {
        nextEntryKey: transfer.trim() ? selectedEntryKey : null,
        leavingTwoPane: true,
      },
      () => {
        setActiveSection(null);
        setCategoryQuery("");
        setFrozenOrderIds(null);
        setCodexReturnTarget(null);
        setGlobalQuery(transfer);
        if (!transfer) {
          shouldFocusGlobalSearchRef.current = true;
        }
      }
    );
  };

  const handleAddLoreEntry = (forcedSection?: EditableCodexSectionId) => {
    if (!data.canEditWorldLore) return;
    const targetSection: EditableCodexSectionId =
      forcedSection ??
      (activeSection && isEditableCodexSection(activeSection)
        ? activeSection
        : "history_culture");
    const sectionMeta = getCodexSectionMeta(targetSection);
    const defaultCat: WorldLoreCategory = sectionMeta.defaultCategory ?? "history";
    duplicateSeqRef.current += 1;
    const newId = `new_lore_${Date.now()}_${duplicateSeqRef.current}`;

    guardCodexNavigation({ nextEntryKey: newId }, () => {
      const newEntry: LoreNode = {
        id: newId,
        world_id: worldId,
        title: "",
        category: defaultCat,
        content: "",
        entity_tags: [],
      };

      onUpdateLoreNodes((prev) => [...prev, newEntry]);
      onMarkDirty();
      setGlobalQuery("");
      setCategoryQuery("");
      setFrozenOrderIds(null);
      setReclassifiedNotice(null);
      setArtifactUnlinkNotice(null);
      setMobileTopicsSheetOpen(false);
      setActiveSection(targetSection);
      setSelectedEntryKey(newId);
      setMobilePane("detail");
      shouldFocusTitleRef.current = true;
    });
  };

  const handleUpdateLore = (loreId: string, patch: Partial<LoreNode>) => {
    onUpdateLoreNodes((prev) =>
      prev.map((ln) => (ln.id === loreId ? { ...ln, ...patch } : ln))
    );
    onMarkDirty();
  };

  const handleCategoryChange = (lore: LoreNode, nextCategory: WorldLoreCategory) => {
    if (lore.category === nextCategory) return;
    const prevCategory = lore.category as WorldLoreCategory;
    const prevSection = getCodexSectionForCategory(prevCategory);
    const nextSection = getCodexSectionForCategory(nextCategory);

    if (prevCategory === "artifact" && nextCategory !== "artifact") {
      setArtifactUnlinkNotice(
        "Reclassifying away from Artifact will unlink any character items referencing this entry on save."
      );
    } else {
      setArtifactUnlinkNotice(null);
    }

    handleUpdateLore(lore.id, {
      category: nextCategory,
      ...(nextCategory !== "history"
        ? { event_timestamp: null, is_major_event: false }
        : {}),
    });
    setFrozenOrderIds(null);

    if (activeSection !== null && prevSection !== nextSection) {
      setActiveSection(nextSection);
      setSelectedEntryKey(lore.id);
      setReclassifiedNotice({
        loreId: lore.id,
        fromSectionLabel: getCodexSectionMeta(prevSection).label,
        toSectionLabel: getCodexSectionMeta(nextSection).label,
        previousCategory: prevCategory,
      });
    } else {
      setReclassifiedNotice(null);
    }
  };

  const handleDuplicateLore = (source: LoreNode) => {
    if (!data.canEditWorldLore) return;
    duplicateSeqRef.current += 1;
    const newId = `new_lore_${Date.now()}_${duplicateSeqRef.current}`;
    const flushedTags = flushWorldLoreTags(
      source.entity_tags,
      pendingWorldLoreTagDrafts[source.id]
    );
    const baseTitle = source.title.trim();
    const copyTitle = baseTitle
      ? `${baseTitle.slice(0, 120 - " (Copy)".length)} (Copy)`
      : "";

    const duplicated: LoreNode = {
      id: newId,
      world_id: worldId,
      title: copyTitle,
      category: source.category,
      content: source.content,
      entity_tags: flushedTags,
    };

    onUpdateLoreNodes((prev) => [...prev, duplicated]);
    onMarkDirty();
    setFrozenOrderIds(null);
    setSelectedEntryKey(data.isGlobalSearchMode ? `lore:${newId}` : newId);
    shouldFocusTitleRef.current = true;
  };

  const handleDeleteLore = (target: LoreNode) => {
    if (!data.canEditWorldLore) return;
    const lookupKey = data.isGlobalSearchMode ? `lore:${target.id}` : target.id;
    const currentIdx = data.visibleRowKeys.indexOf(lookupKey);
    const nextNeighborId =
      data.visibleRowKeys[currentIdx + 1] ?? data.visibleRowKeys[currentIdx - 1] ?? null;

    if (target.category === "artifact") {
      setArtifactUnlinkNotice(
        `Deleted Artifact "${getLoreDisplayTitle(target.title)}". Any character items referencing it will be unlinked on save.`
      );
    }

    onUpdateLoreNodes((prev) => prev.filter((ln) => ln.id !== target.id));
    onUpdatePendingTagDrafts((prev) => {
      if (!(target.id in prev)) return prev;
      const copy = { ...prev };
      delete copy[target.id];
      return copy;
    });
    onMarkDirty();
    setFrozenOrderIds(null);
    if (reclassifiedNotice?.loreId === target.id) {
      setReclassifiedNotice(null);
    }
    setSelectedEntryKey(nextNeighborId);
  };

  const handleJumpToLoreId = (loreId: string) => {
    const target = loreNodes.find((ln) => ln.id === loreId);
    if (!target) return;
    guardCodexNavigation({ nextEntryKey: target.id }, () => {
      setGlobalQuery("");
      setCategoryQuery("");
      setFrozenOrderIds(null);
      setCharFocusTarget(null);
      setActiveSection(getCodexSectionForCategory(target.category));
      setSelectedEntryKey(target.id);
    });
  };

  const handleSearchInputKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>,
    value: string,
    clear: () => void
  ) => {
    if (e.key === "Escape" && value.length > 0) {
      e.preventDefault();
      e.stopPropagation();
      clear();
    }
  };

  const handleListKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (isEditableKeyboardTarget(e.target, e.currentTarget)) return;
    if (data.visibleRowKeys.length === 0) return;
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;

    e.preventDefault();
    const currIdx = selectedEntryKey ? data.visibleRowKeys.indexOf(selectedEntryKey) : -1;
    const nextIdx =
      e.key === "ArrowDown"
        ? currIdx < data.visibleRowKeys.length - 1
          ? currIdx + 1
          : 0
        : currIdx > 0
          ? currIdx - 1
          : data.visibleRowKeys.length - 1;
    const nextKey = data.visibleRowKeys[nextIdx];
    guardCodexNavigation({ nextEntryKey: nextKey }, () => {
      setFrozenOrderIds(null);
      setSelectedEntryKey(nextKey);
    });
  };

  return {
    data,
    activeSection,
    hasUnsavedCodexEditor,
    scheduleDiscardEpoch,
    pendingCodexNav,
    confirmPendingCodexNav,
    cancelPendingCodexNav,
    globalQuery,
    handleGlobalQueryChange,
    handleClearGlobalSearch,
    handleSearchAllFromCategory,
    categoryQuery,
    setCategoryQuery,
    selectedEntryKey,
    charFocusTarget,
    setCharFocusTarget,
    setExpandedContainerIds,
    setExpandedMechanicsSubcats,
    codexReturnTarget,
    mechanicsReturnTarget: codexReturnTarget,
    setCodexReturnTarget,
    highlightedLoreId,
    mobilePane,
    setMobilePane,
    mobileTopicsSheetOpen,
    setMobileTopicsSheetOpen,
    setFrozenOrderIds,
    reclassifiedNotice,
    setReclassifiedNotice,
    artifactUnlinkNotice,
    lightboxImage,
    setLightboxImage,
    globalSearchInputRef,
    titleInputRef,
    shouldFocusGlobalSearchRef,
    selectEntryForDetail,
    handleOpenSection,
    handleOpenMechanicsTopic,
    handleReturnFromMechanics,
    handleBackToHub,
    handleAddLoreEntry,
    handleUpdateLore,
    handleCategoryChange,
    handleDuplicateLore,
    handleDeleteLore,
    handleJumpToLoreId,
    handleSearchInputKeyDown,
    handleListKeyDown,
  };
}
