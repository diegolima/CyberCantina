import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  AppliedProseHintRecord,
  ComposerTrayId,
  ProseGuidanceEntry,
} from "../../../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  type AppendNarratorHintStatus,
} from "../../../utils/mentions";
import {
  appendStagedProseGuidanceHint,
  applyTopStagedProseGuidanceHints,
  canAddProseGuidanceEntry,
  cloneProseGuidanceEntries,
  combineProseGuidanceEntries,
  createProseGuidanceEntry,
  type DiagnosticHintMeta,
  extractAppliedProseHintsForSend,
  getMaxLengthForProseGuidanceRow,
  joinProseGuidanceEntries,
  mergeProseGuidanceForSend,
  proseGuidanceEntriesFromSavedTurn,
  pruneEmptyProseGuidanceEntries,
} from "../../../utils/proseGuidance";
import type { ChatComposerProseGuidanceProps } from "../composer/composerHelpers";

export interface UseProseGuidanceStateParams {
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  inputTextRef: React.MutableRefObject<string>;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  autoEntries?: ProseGuidanceEntry[];
  autoModeEnabled?: boolean;
  autoModePausedForEdit?: boolean;
  onToggleAutoMode?: (enabled: boolean) => void;
  onOpenProseVariety?: () => void;
  onSnoozeAutoHint?: (hintId: string, label?: string) => void;
  onSnoozeAutoHints?: (
    items: ReadonlyArray<{ hintId: string; label?: string }>
  ) => void;
}

const CAP_NOTICE_TEXT = `Prose guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters. Shorten or remove an entry first.`;

export function useProseGuidanceState({
  activeTray,
  setActiveTray,
  inputTextRef,
  textareaRef,
  autoEntries = [],
  autoModeEnabled = false,
  autoModePausedForEdit = false,
  onToggleAutoMode,
  onOpenProseVariety,
  onSnoozeAutoHint,
  onSnoozeAutoHints,
}: UseProseGuidanceStateParams) {
  const [manualEntries, setManualEntries] = useState<ProseGuidanceEntry[]>([]);
  const [promotedAutoIds, setPromotedAutoIds] = useState<string[]>([]);
  const manualEntriesRef = useRef<ProseGuidanceEntry[]>(manualEntries);
  const promotedAutoIdsRef = useRef<string[]>(promotedAutoIds);
  const [pulseNonce, setPulseNonce] = useState(0);
  const [isPulsing, setIsPulsing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const rowInputRefs = useRef<Map<string, HTMLInputElement>>(new Map());
  const pendingFocusIdRef = useRef<string | null>(null);
  const prevTrayRef = useRef<ComposerTrayId>(activeTray);

  const visibleAutoEntries = useMemo(() => {
    if (autoEntries.length === 0) return [];
    const promotedSet = new Set(promotedAutoIds);
    return autoEntries.filter(
      (entry) =>
        !entry.diagnosticHintId || !promotedSet.has(entry.diagnosticHintId)
    );
  }, [autoEntries, promotedAutoIds]);

  const stagedEntries = useMemo(
    () => combineProseGuidanceEntries(visibleAutoEntries, manualEntries),
    [visibleAutoEntries, manualEntries]
  );
  const stagedEntriesRef = useRef<ProseGuidanceEntry[]>(stagedEntries);
  stagedEntriesRef.current = stagedEntries;
  const visibleAutoEntriesRef = useRef<ProseGuidanceEntry[]>(visibleAutoEntries);
  visibleAutoEntriesRef.current = visibleAutoEntries;

  const commitManualEntries = useCallback((next: ProseGuidanceEntry[]) => {
    manualEntriesRef.current = next;
    setManualEntries(next);
  }, []);

  const commitPromotedAutoIds = useCallback((next: string[]) => {
    promotedAutoIdsRef.current = next;
    setPromotedAutoIds(next);
  }, []);

  // Prune empty manual rows whenever the tray closes or switches to another tray
  useEffect(() => {
    const prevTray = prevTrayRef.current;
    prevTrayRef.current = activeTray;
    if (prevTray === "prose_guidance" && activeTray !== "prose_guidance") {
      const pruned = pruneEmptyProseGuidanceEntries(manualEntriesRef.current);
      if (pruned.length !== manualEntriesRef.current.length) {
        commitManualEntries(pruned);
      }
      setNotice(null);
    }
  }, [activeTray, commitManualEntries]);

  // Brief highlight pulse when inline @narrator: lines stage into the collapsed bar
  useEffect(() => {
    if (pulseNonce === 0) return undefined;
    setIsPulsing(true);
    const timer = window.setTimeout(() => setIsPulsing(false), 750);
    return () => window.clearTimeout(timer);
  }, [pulseNonce]);

  // Focus newly added or opened row input when drawer is open
  useEffect(() => {
    if (activeTray !== "prose_guidance") return;
    const targetId = pendingFocusIdRef.current;
    if (!targetId) return;
    const raf = window.requestAnimationFrame(() => {
      const el = rowInputRefs.current.get(targetId);
      if (el) {
        el.focus();
        pendingFocusIdRef.current = null;
      }
    });
    return () => window.cancelAnimationFrame(raf);
  }, [activeTray, stagedEntries]);

  const registerRowInputRef = useCallback(
    (id: string, el: HTMLInputElement | null) => {
      if (el) {
        rowInputRefs.current.set(id, el);
      } else {
        rowInputRefs.current.delete(id);
      }
    },
    []
  );

  const expandPanel = useCallback(() => {
    setNotice(null);
    setActiveTray("prose_guidance");
  }, [setActiveTray]);

  const openPanelForNewEntry = useCallback(() => {
    const currCombined = stagedEntriesRef.current;
    const currManual = manualEntriesRef.current;
    if (!canAddProseGuidanceEntry(currCombined)) {
      setNotice(CAP_NOTICE_TEXT);
      const last = currCombined[currCombined.length - 1];
      if (last) {
        pendingFocusIdRef.current = last.id;
      }
      setActiveTray("prose_guidance");
      return;
    }

    const lastManual = currManual[currManual.length - 1];
    if (lastManual && lastManual.text.trim() === "") {
      pendingFocusIdRef.current = lastManual.id;
      setNotice(null);
      setActiveTray("prose_guidance");
      return;
    }

    const newEntry = createProseGuidanceEntry("", { source: "manual" });
    pendingFocusIdRef.current = newEntry.id;
    commitManualEntries([...currManual, newEntry]);
    setNotice(null);
    setActiveTray("prose_guidance");
  }, [commitManualEntries, setActiveTray]);

  const collapsePanel = useCallback(() => {
    const pruned = pruneEmptyProseGuidanceEntries(manualEntriesRef.current);
    commitManualEntries(pruned);
    setNotice(null);
    setActiveTray("none");
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => textareaRef.current?.focus());
    }
  }, [commitManualEntries, setActiveTray, textareaRef]);

  const addEntry = useCallback(() => {
    const currCombined = stagedEntriesRef.current;
    const currManual = manualEntriesRef.current;
    if (!canAddProseGuidanceEntry(currCombined)) {
      setNotice(CAP_NOTICE_TEXT);
      return;
    }
    const lastManual = currManual[currManual.length - 1];
    if (lastManual && lastManual.text.trim() === "") {
      rowInputRefs.current.get(lastManual.id)?.focus();
      setNotice(null);
      return;
    }
    const newEntry = createProseGuidanceEntry("", { source: "manual" });
    pendingFocusIdRef.current = newEntry.id;
    commitManualEntries([...currManual, newEntry]);
    setNotice(null);
  }, [commitManualEntries]);

  const updateEntry = useCallback(
    (id: string, nextText: string) => {
      const currCombined = stagedEntriesRef.current;
      const target = currCombined.find((entry) => entry.id === id);
      if (!target) return;

      const maxLen = getMaxLengthForProseGuidanceRow(currCombined, id);
      const sanitized = nextText.replace(/[\r\n]+/g, " ");
      const clamped = sanitized.slice(0, maxLen);

      if (target.source === "auto") {
        if (
          target.diagnosticHintId &&
          !promotedAutoIdsRef.current.includes(target.diagnosticHintId)
        ) {
          commitPromotedAutoIds([
            ...promotedAutoIdsRef.current,
            target.diagnosticHintId,
          ]);
        }
        const promoted: ProseGuidanceEntry = {
          ...target,
          text: clamped,
          source: "manual",
          scopedActorIds: undefined,
          isCharacterCardTerm: undefined,
        };
        commitManualEntries([...manualEntriesRef.current, promoted]);
        setNotice(null);
        return;
      }

      const next = manualEntriesRef.current.map((entry) =>
        entry.id === id ? { ...entry, text: clamped } : entry
      );
      commitManualEntries(next);
      setNotice(null);
    },
    [commitManualEntries, commitPromotedAutoIds]
  );

  const removeEntry = useCallback(
    (id: string) => {
      const currCombined = stagedEntriesRef.current;
      const target = currCombined.find((entry) => entry.id === id);
      if (target?.source === "auto" && target.diagnosticHintId) {
        onSnoozeAutoHint?.(
          target.diagnosticHintId,
          target.label || target.targetTerm
        );
        setNotice(null);
        if (currCombined.length <= 1) {
          setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev));
        }
        return;
      }

      const nextManual = manualEntriesRef.current.filter(
        (entry) => entry.id !== id
      );
      commitManualEntries(nextManual);
      setNotice(null);
      if (nextManual.length === 0 && visibleAutoEntriesRef.current.length === 0) {
        setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev));
      }
    },
    [commitManualEntries, onSnoozeAutoHint, setActiveTray]
  );

  // Non-snoozing reset for turn submission and campaign/branch switches
  const clearAll = useCallback(() => {
    commitManualEntries([]);
    commitPromotedAutoIds([]);
    setNotice(null);
    setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev));
  }, [commitManualEntries, commitPromotedAutoIds, setActiveTray]);

  // Explicit user clear (Drawer "Clear All" & Collapsed Bar "×"): clears manual rows + snoozes active Auto rows
  const clearAllByUser = useCallback(() => {
    const activeAutos = visibleAutoEntriesRef.current
      .filter((entry) => Boolean(entry.diagnosticHintId))
      .map((entry) => ({
        hintId: entry.diagnosticHintId!,
        label: entry.label || entry.targetTerm,
      }));
    commitManualEntries([]);
    commitPromotedAutoIds([]);
    setNotice(null);
    setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev));
    if (activeAutos.length > 0) {
      onSnoozeAutoHints?.(activeAutos);
    }
  }, [commitManualEntries, commitPromotedAutoIds, onSnoozeAutoHints, setActiveTray]);

  const hydrateFromGuidance = useCallback(
    (
      guidance: string | null | undefined,
      appliedHints?: readonly AppliedProseHintRecord[] | null
    ) => {
      commitPromotedAutoIds([]);
      commitManualEntries(
        proseGuidanceEntriesFromSavedTurn(guidance, appliedHints)
      );
      setNotice(null);
    },
    [commitManualEntries, commitPromotedAutoIds]
  );

  const restoreEntries = useCallback(
    (entries: readonly ProseGuidanceEntry[]) => {
      const restoredManual = cloneProseGuidanceEntries(
        entries.filter((entry) => entry.source !== "auto")
      );
      const restoredPromoted = restoredManual
        .map((entry) => entry.diagnosticHintId)
        .filter((id): id is string => Boolean(id));
      commitPromotedAutoIds(restoredPromoted);
      commitManualEntries(restoredManual);
      setNotice(null);
    },
    [commitManualEntries, commitPromotedAutoIds]
  );

  const stageInlineLine = useCallback(
    (lineText: string): AppendNarratorHintStatus => {
      const currCombined = stagedEntriesRef.current;
      const res = appendStagedProseGuidanceHint(currCombined, lineText, "");
      if (res.status === "limit_reached") {
        setNotice(CAP_NOTICE_TEXT);
        return "limit_reached";
      }
      if (res.status === "added") {
        const addedRow = res.nextEntries[res.nextEntries.length - 1];
        if (addedRow) {
          commitManualEntries([...manualEntriesRef.current, addedRow]);
        }
      }
      setNotice(null);
      setPulseNonce((n) => n + 1);
      return res.status;
    },
    [commitManualEntries]
  );

  const stageInlineLines = useCallback(
    (lines: readonly string[]) => {
      const currCombined = stagedEntriesRef.current;
      const res = applyTopStagedProseGuidanceHints(
        currCombined,
        lines,
        "",
        lines.length
      );
      if (res.addedCount > 0) {
        const addedRows = res.nextEntries.slice(currCombined.length);
        commitManualEntries([...manualEntriesRef.current, ...addedRows]);
        setPulseNonce((n) => n + 1);
      } else if (res.duplicateCount > 0 && !res.limitReached) {
        setPulseNonce((n) => n + 1);
      }
      if (res.limitReached) {
        setNotice(CAP_NOTICE_TEXT);
      } else {
        setNotice(null);
      }
      return res;
    },
    [commitManualEntries]
  );

  const insertDiagnosticHint = useCallback(
    (hintText: string, meta?: DiagnosticHintMeta): AppendNarratorHintStatus => {
      const currCombined = stagedEntriesRef.current;
      const res = appendStagedProseGuidanceHint(
        currCombined,
        hintText,
        inputTextRef.current,
        meta
      );
      if (res.status === "added") {
        const addedRow = res.nextEntries[res.nextEntries.length - 1];
        if (addedRow) {
          commitManualEntries([...manualEntriesRef.current, addedRow]);
        }
        setNotice(null);
        setPulseNonce((n) => n + 1);
      }
      return res.status;
    },
    [commitManualEntries, inputTextRef]
  );

  const applyTopDiagnosticHints = useCallback(
    (
      hints: readonly string[],
      metas?: readonly (DiagnosticHintMeta | undefined)[]
    ) => {
      const currCombined = stagedEntriesRef.current;
      const res = applyTopStagedProseGuidanceHints(
        currCombined,
        hints,
        inputTextRef.current,
        3,
        metas
      );
      if (res.addedCount > 0) {
        const addedRows = res.nextEntries.slice(currCombined.length);
        commitManualEntries([...manualEntriesRef.current, ...addedRows]);
        setNotice(null);
        setPulseNonce((n) => n + 1);
      }
      return {
        addedCount: res.addedCount,
        duplicateCount: res.duplicateCount,
        limitReached: res.limitReached,
      };
    },
    [commitManualEntries, inputTextRef]
  );

  const getMergedForSend = useCallback(
    (inlineGuidance: string | null | undefined): string | null =>
      mergeProseGuidanceForSend(stagedEntriesRef.current, inlineGuidance),
    []
  );

  const getAppliedProseHintsForSend = useCallback(
    (): AppliedProseHintRecord[] =>
      extractAppliedProseHintsForSend(stagedEntriesRef.current),
    []
  );

  const dismissNotice = useCallback(() => setNotice(null), []);

  const nonEmptyEntries = useMemo(
    () => pruneEmptyProseGuidanceEntries(stagedEntries),
    [stagedEntries]
  );
  const nonEmptyCount = nonEmptyEntries.length;
  const autoCount = useMemo(
    () => nonEmptyEntries.filter((entry) => entry.source === "auto").length,
    [nonEmptyEntries]
  );
  const firstEntryPreview =
    nonEmptyCount === 1 ? nonEmptyEntries[0].text.trim() : null;
  const joinedGuidance = useMemo(
    () => joinProseGuidanceEntries(stagedEntries),
    [stagedEntries]
  );
  const totalChars = joinedGuidance.length;

  const composerProseGuidanceProps: ChatComposerProseGuidanceProps = useMemo(
    () => ({
      entries: stagedEntries,
      nonEmptyCount,
      autoCount,
      autoModeEnabled,
      autoModePausedForEdit,
      firstEntryPreview,
      totalChars,
      isPulsing,
      notice,
      onExpand: expandPanel,
      onOpenForNewEntry: openPanelForNewEntry,
      onCollapse: collapsePanel,
      onAddEntry: addEntry,
      onUpdateEntry: updateEntry,
      onRemoveEntry: removeEntry,
      onClearAll: clearAllByUser,
      onToggleAutoMode,
      onOpenProseVariety,
      onStageInlineLine: stageInlineLine,
      onDismissNotice: dismissNotice,
      registerRowInputRef,
    }),
    [
      stagedEntries,
      nonEmptyCount,
      autoCount,
      autoModeEnabled,
      autoModePausedForEdit,
      firstEntryPreview,
      totalChars,
      isPulsing,
      notice,
      expandPanel,
      openPanelForNewEntry,
      collapsePanel,
      addEntry,
      updateEntry,
      removeEntry,
      clearAllByUser,
      onToggleAutoMode,
      onOpenProseVariety,
      stageInlineLine,
      dismissNotice,
      registerRowInputRef,
    ]
  );

  return {
    stagedEntries,
    stagedEntriesRef,
    nonEmptyCount,
    autoCount,
    joinedGuidance,
    totalChars,
    composerProseGuidanceProps,
    expandPanel,
    openPanelForNewEntry,
    collapsePanel,
    clearAll,
    clearAllByUser,
    hydrateFromGuidance,
    restoreEntries,
    stageInlineLine,
    stageInlineLines,
    insertDiagnosticHint,
    applyTopDiagnosticHints,
    getMergedForSend,
    getAppliedProseHintsForSend,
  };
}
