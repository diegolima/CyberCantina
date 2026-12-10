import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ComposerTrayId, ProseGuidanceEntry } from "../../../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  type AppendNarratorHintStatus,
} from "../../../utils/mentions";
import {
  appendStagedProseGuidanceHint,
  applyTopStagedProseGuidanceHints,
  cloneProseGuidanceEntries,
  createProseGuidanceEntry,
  getMaxLengthForProseGuidanceRow,
  getProseGuidanceTotalChars,
  joinProseGuidanceEntries,
  mergeProseGuidanceForSend,
  proseGuidanceEntriesFromText,
  pruneEmptyProseGuidanceEntries,
} from "../../../utils/proseGuidance";
import type { ChatComposerProseGuidanceProps } from "../composer/composerHelpers";

export interface UseProseGuidanceStateParams {
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  inputTextRef: React.MutableRefObject<string>;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
}

const CAP_NOTICE_TEXT = `Prose guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters. Shorten or remove an entry first.`;

export function useProseGuidanceState({
  activeTray,
  setActiveTray,
  inputTextRef,
  textareaRef,
}: UseProseGuidanceStateParams) {
  const [stagedEntries, setStagedEntries] = useState<ProseGuidanceEntry[]>([]);
  const stagedEntriesRef = useRef<ProseGuidanceEntry[]>(stagedEntries);
  const [pulseNonce, setPulseNonce] = useState(0);
  const [isPulsing, setIsPulsing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const rowInputRefs = useRef<Map<string, HTMLInputElement>>(new Map());
  const pendingFocusIdRef = useRef<string | null>(null);
  const prevTrayRef = useRef<ComposerTrayId>(activeTray);

  const commitEntries = useCallback(
    (next: ProseGuidanceEntry[]) => {
      stagedEntriesRef.current = next;
      setStagedEntries(next);
    },
    []
  );

  // Prune empty rows whenever the tray closes or switches to another tray
  useEffect(() => {
    const prevTray = prevTrayRef.current;
    prevTrayRef.current = activeTray;
    if (prevTray === "prose_guidance" && activeTray !== "prose_guidance") {
      const pruned = pruneEmptyProseGuidanceEntries(stagedEntriesRef.current);
      if (pruned.length !== stagedEntriesRef.current.length) {
        commitEntries(pruned);
      }
      setNotice(null);
    }
  }, [activeTray, commitEntries]);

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
    const curr = stagedEntriesRef.current;
    const currentChars = getProseGuidanceTotalChars(curr);
    if (currentChars >= PROSE_GUIDANCE_MAX_CHARS) {
      setNotice(CAP_NOTICE_TEXT);
      const last = curr[curr.length - 1];
      if (last) {
        pendingFocusIdRef.current = last.id;
      }
      setActiveTray("prose_guidance");
      return;
    }

    const last = curr[curr.length - 1];
    if (last && last.text.trim() === "") {
      pendingFocusIdRef.current = last.id;
      setNotice(null);
      setActiveTray("prose_guidance");
      return;
    }

    const newEntry = createProseGuidanceEntry("");
    pendingFocusIdRef.current = newEntry.id;
    commitEntries([...curr, newEntry]);
    setNotice(null);
    setActiveTray("prose_guidance");
  }, [commitEntries, setActiveTray]);

  const collapsePanel = useCallback(() => {
    const pruned = pruneEmptyProseGuidanceEntries(stagedEntriesRef.current);
    commitEntries(pruned);
    setNotice(null);
    setActiveTray("none");
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => textareaRef.current?.focus());
    }
  }, [commitEntries, setActiveTray, textareaRef]);

  const addEntry = useCallback(() => {
    const curr = stagedEntriesRef.current;
    if (getProseGuidanceTotalChars(curr) >= PROSE_GUIDANCE_MAX_CHARS) {
      setNotice(CAP_NOTICE_TEXT);
      return;
    }
    const last = curr[curr.length - 1];
    if (last && last.text.trim() === "") {
      rowInputRefs.current.get(last.id)?.focus();
      setNotice(null);
      return;
    }
    const newEntry = createProseGuidanceEntry("");
    pendingFocusIdRef.current = newEntry.id;
    commitEntries([...curr, newEntry]);
    setNotice(null);
  }, [commitEntries]);

  const updateEntry = useCallback(
    (id: string, nextText: string) => {
      const curr = stagedEntriesRef.current;
      const maxLen = getMaxLengthForProseGuidanceRow(curr, id);
      const clamped = nextText.slice(0, maxLen);
      const next = curr.map((entry) =>
        entry.id === id ? { ...entry, text: clamped } : entry
      );
      commitEntries(next);
      setNotice(null);
    },
    [commitEntries]
  );

  const removeEntry = useCallback(
    (id: string) => {
      const next = stagedEntriesRef.current.filter((entry) => entry.id !== id);
      commitEntries(next);
      setNotice(null);
      if (next.length === 0 && activeTray === "prose_guidance") {
        setActiveTray("none");
      }
    },
    [activeTray, commitEntries, setActiveTray]
  );

  const clearAll = useCallback(() => {
    commitEntries([]);
    setNotice(null);
    if (activeTray === "prose_guidance") {
      setActiveTray("none");
    }
  }, [activeTray, commitEntries, setActiveTray]);

  const hydrateFromGuidance = useCallback(
    (guidance: string | null | undefined) => {
      commitEntries(proseGuidanceEntriesFromText(guidance));
      setNotice(null);
    },
    [commitEntries]
  );

  const restoreEntries = useCallback(
    (entries: readonly ProseGuidanceEntry[]) => {
      commitEntries(cloneProseGuidanceEntries(entries));
      setNotice(null);
    },
    [commitEntries]
  );

  const stageInlineLine = useCallback(
    (lineText: string): AppendNarratorHintStatus => {
      const res = appendStagedProseGuidanceHint(
        stagedEntriesRef.current,
        lineText,
        ""
      );
      if (res.status === "limit_reached") {
        setNotice(CAP_NOTICE_TEXT);
        return "limit_reached";
      }
      commitEntries(res.nextEntries);
      setNotice(null);
      setPulseNonce((n) => n + 1);
      return res.status;
    },
    [commitEntries]
  );

  const stageInlineLines = useCallback(
    (lines: readonly string[]) => {
      const res = applyTopStagedProseGuidanceHints(
        stagedEntriesRef.current,
        lines,
        "",
        lines.length
      );
      if (res.addedCount > 0) {
        commitEntries(res.nextEntries);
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
    [commitEntries]
  );

  const insertDiagnosticHint = useCallback(
    (hintText: string): AppendNarratorHintStatus => {
      const res = appendStagedProseGuidanceHint(
        stagedEntriesRef.current,
        hintText,
        inputTextRef.current
      );
      if (res.status === "added") {
        commitEntries(res.nextEntries);
        setNotice(null);
        setPulseNonce((n) => n + 1);
      }
      return res.status;
    },
    [commitEntries, inputTextRef]
  );

  const applyTopDiagnosticHints = useCallback(
    (hints: readonly string[]) => {
      const res = applyTopStagedProseGuidanceHints(
        stagedEntriesRef.current,
        hints,
        inputTextRef.current
      );
      if (res.addedCount > 0) {
        commitEntries(res.nextEntries);
        setNotice(null);
        setPulseNonce((n) => n + 1);
      }
      return {
        addedCount: res.addedCount,
        duplicateCount: res.duplicateCount,
        limitReached: res.limitReached,
      };
    },
    [commitEntries, inputTextRef]
  );

  const getMergedForSend = useCallback(
    (inlineGuidance: string | null | undefined): string | null =>
      mergeProseGuidanceForSend(stagedEntriesRef.current, inlineGuidance),
    []
  );

  const dismissNotice = useCallback(() => setNotice(null), []);

  const nonEmptyEntries = useMemo(
    () => pruneEmptyProseGuidanceEntries(stagedEntries),
    [stagedEntries]
  );
  const nonEmptyCount = nonEmptyEntries.length;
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
      onClearAll: clearAll,
      onStageInlineLine: stageInlineLine,
      onDismissNotice: dismissNotice,
      registerRowInputRef,
    }),
    [
      stagedEntries,
      nonEmptyCount,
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
      clearAll,
      stageInlineLine,
      dismissNotice,
      registerRowInputRef,
    ]
  );

  return {
    stagedEntries,
    stagedEntriesRef,
    nonEmptyCount,
    joinedGuidance,
    totalChars,
    composerProseGuidanceProps,
    expandPanel,
    openPanelForNewEntry,
    collapsePanel,
    clearAll,
    hydrateFromGuidance,
    restoreEntries,
    stageInlineLine,
    stageInlineLines,
    insertDiagnosticHint,
    applyTopDiagnosticHints,
    getMergedForSend,
  };
}
