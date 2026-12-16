import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import {
  type CampaignChapterRecord,
  type CampaignStateBundle,
  DESKTOP_UNCHAPTERED_LIMIT,
  MOBILE_UNCHAPTERED_LIMIT,
  MOBILE_VIEWPORT_MAX_WIDTH,
  type TurnNodeRecord,
} from "../types";
import { findChapterForTurnIdInTree, getActiveBranchTreeNodes } from "../utils/turnTree";

export interface UseCampaignLazyTurnsParams {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
}

export interface UseCampaignLazyTurnsResult {
  expandedChapterIds: Record<string, boolean>;
  loadedChaptersById: Record<string, TurnNodeRecord[]>;
  chapterLoadingIds: Record<string, boolean>;
  chapterErrorsById: Record<string, string>;
  isLoadingEarlier: boolean;
  loadEarlierError: string | null;
  toggleChapter: (chapterId: string) => void;
  retryChapter: (chapterId: string) => void;
  loadEarlierUnchapteredTurns: (opts?: {
    throughTurnId?: string;
  }) => Promise<TurnNodeRecord[] | null>;
  ensureTurnLoaded: (turnId: string) => Promise<boolean>;
  patchLoadedTurn: (turn: TurnNodeRecord) => void;
  resetAll: () => void;
}

function getDefaultWindowLimit(): number {
  if (typeof window === "undefined") return DESKTOP_UNCHAPTERED_LIMIT;
  return window.innerWidth <= MOBILE_VIEWPORT_MAX_WIDTH
    ? MOBILE_UNCHAPTERED_LIMIT
    : DESKTOP_UNCHAPTERED_LIMIT;
}

function buildChapterSignature(chapters: CampaignChapterRecord[] | undefined): string {
  if (!chapters || chapters.length === 0) return "";
  return chapters
    .map((c) => `${c.id}:${c.start_turn_id}:${c.end_turn_id}:${c.turn_count}`)
    .join("|");
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}

/**
 * Manages lazy on-demand turn fetching for closed chapters and windowed unchaptered history,
 * including collapse-time memory eviction and campaign/branch race guards.
 */
export function useCampaignLazyTurns({
  bundle,
  setBundle,
}: UseCampaignLazyTurnsParams): UseCampaignLazyTurnsResult {
  const [expandedChapterIds, setExpandedChapterIds] = useState<Record<string, boolean>>({});
  const [loadedChaptersById, setLoadedChaptersById] = useState<
    Record<string, TurnNodeRecord[]>
  >({});
  const [chapterLoadingIds, setChapterLoadingIds] = useState<Record<string, boolean>>({});
  const [chapterErrorsById, setChapterErrorsById] = useState<Record<string, string>>({});
  const [isLoadingEarlier, setIsLoadingEarlier] = useState(false);
  const [loadEarlierError, setLoadEarlierError] = useState<string | null>(null);

  const chapterControllersRef = useRef<Map<string, AbortController>>(new Map());
  const chapterInFlightPromisesRef = useRef<Map<string, Promise<TurnNodeRecord[]>>>(
    new Map(),
  );
  const earlierControllerRef = useRef<AbortController | null>(null);
  const earlierReqSeqRef = useRef(0);

  const bundleRef = useRef(bundle);
  bundleRef.current = bundle;
  const expandedRef = useRef(expandedChapterIds);
  expandedRef.current = expandedChapterIds;
  const loadedRef = useRef(loadedChaptersById);
  loadedRef.current = loadedChaptersById;

  const campaignId = bundle?.campaign.id ?? null;
  const activeLeafTurnId = bundle?.campaign.active_leaf_turn_id ?? null;
  const chaptersSignature = useMemo(
    () => buildChapterSignature(bundle?.chapters),
    [bundle?.chapters],
  );

  const abortAllRequests = useCallback(() => {
    for (const ctrl of chapterControllersRef.current.values()) {
      ctrl.abort();
    }
    chapterControllersRef.current.clear();
    chapterInFlightPromisesRef.current.clear();
    if (earlierControllerRef.current) {
      earlierControllerRef.current.abort();
      earlierControllerRef.current = null;
    }
    earlierReqSeqRef.current += 1;
  }, []);

  const resetAll = useCallback(() => {
    abortAllRequests();
    setExpandedChapterIds({});
    setLoadedChaptersById({});
    setChapterLoadingIds({});
    setChapterErrorsById({});
    setIsLoadingEarlier(false);
    setLoadEarlierError(null);
  }, [abortAllRequests]);

  // Cleanup all in-flight fetches on unmount
  useEffect(() => {
    return () => {
      abortAllRequests();
    };
  }, [abortAllRequests]);

  // Reset completely when switching campaigns or closing campaign
  const prevCampaignIdRef = useRef<string | null>(campaignId);
  useEffect(() => {
    if (prevCampaignIdRef.current !== campaignId) {
      prevCampaignIdRef.current = campaignId;
      resetAll();
    }
  }, [campaignId, resetAll]);

  // Evict removed or reshaped chapters when chapter spans change (split/reopen/boundary edit/checkout)
  useEffect(() => {
    const currentChapters = bundleRef.current?.chapters ?? [];
    const byId = new Map(currentChapters.map((c) => [c.id, c]));
    const staleIds = new Set<string>();

    for (const cid of Object.keys(loadedRef.current)) {
      const ch = byId.get(cid);
      const loaded = loadedRef.current[cid];
      if (
        !ch ||
        (loaded.length > 0 &&
          (loaded[0].id !== ch.start_turn_id ||
            loaded[loaded.length - 1].id !== ch.end_turn_id ||
            loaded.length !== ch.turn_count))
      ) {
        staleIds.add(cid);
      }
    }
    for (const cid of Object.keys(expandedRef.current)) {
      if (!byId.has(cid)) {
        staleIds.add(cid);
      }
    }

    if (staleIds.size === 0) return;

    for (const cid of staleIds) {
      chapterControllersRef.current.get(cid)?.abort();
      chapterControllersRef.current.delete(cid);
      chapterInFlightPromisesRef.current.delete(cid);
    }

    setExpandedChapterIds((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const cid of staleIds) {
        if (cid in next) {
          delete next[cid];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
    setLoadedChaptersById((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const cid of staleIds) {
        if (cid in next) {
          delete next[cid];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
    setChapterLoadingIds((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const cid of staleIds) {
        if (cid in next) {
          delete next[cid];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
    setChapterErrorsById((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const cid of staleIds) {
        if (cid in next) {
          delete next[cid];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [chaptersSignature, activeLeafTurnId]);

  const fetchChapterTurns = useCallback(
    async (chapterId: string): Promise<TurnNodeRecord[]> => {
      const currBundle = bundleRef.current;
      if (!currBundle) return [];
      if (currBundle.bundle_mode !== "slim") {
        return loadedRef.current[chapterId] ?? [];
      }
      const existingLoaded = loadedRef.current[chapterId];
      if (existingLoaded) {
        return existingLoaded;
      }
      const inFlight = chapterInFlightPromisesRef.current.get(chapterId);
      if (inFlight) {
        return inFlight;
      }

      const reqCampaignId = currBundle.campaign.id;
      const ctrl = new AbortController();
      chapterControllersRef.current.set(chapterId, ctrl);
      setChapterLoadingIds((prev) => ({ ...prev, [chapterId]: true }));
      setChapterErrorsById((prev) => {
        if (!(chapterId in prev)) return prev;
        const next = { ...prev };
        delete next[chapterId];
        return next;
      });

      const promise = (async (): Promise<TurnNodeRecord[]> => {
        try {
          const res = await api.getChapterTurns(reqCampaignId, chapterId, ctrl.signal);
          if (
            ctrl.signal.aborted ||
            bundleRef.current?.campaign.id !== reqCampaignId
          ) {
            return [];
          }
          setLoadedChaptersById((prev) => ({
            ...prev,
            [chapterId]: res.turns,
          }));
          if (res.pov_views_by_turn_id && Object.keys(res.pov_views_by_turn_id).length > 0) {
            const incomingViews = res.pov_views_by_turn_id;
            setBundle((prev) =>
              prev && prev.campaign.id === reqCampaignId
                ? {
                    ...prev,
                    pov_views_by_turn_id: {
                      ...(prev.pov_views_by_turn_id ?? {}),
                      ...incomingViews,
                    },
                  }
                : prev
            );
          }
          setChapterLoadingIds((prev) => {
            const next = { ...prev };
            delete next[chapterId];
            return next;
          });
          return res.turns;
        } catch (err) {
          if (ctrl.signal.aborted || isAbortError(err)) {
            return [];
          }
          const msg = err instanceof Error ? err.message : String(err);
          setChapterLoadingIds((prev) => {
            const next = { ...prev };
            delete next[chapterId];
            return next;
          });
          setChapterErrorsById((prev) => ({
            ...prev,
            [chapterId]: msg,
          }));
          return [];
        } finally {
          if (chapterControllersRef.current.get(chapterId) === ctrl) {
            chapterControllersRef.current.delete(chapterId);
          }
          chapterInFlightPromisesRef.current.delete(chapterId);
        }
      })();

      chapterInFlightPromisesRef.current.set(chapterId, promise);
      return promise;
    },
    [setBundle],
  );

  const toggleChapter = useCallback(
    (chapterId: string) => {
      const wasExpanded = Boolean(expandedRef.current[chapterId]);
      if (wasExpanded) {
        chapterControllersRef.current.get(chapterId)?.abort();
        chapterControllersRef.current.delete(chapterId);
        chapterInFlightPromisesRef.current.delete(chapterId);
        setExpandedChapterIds((prev) => {
          if (!(chapterId in prev)) return prev;
          const next = { ...prev };
          delete next[chapterId];
          return next;
        });
        setLoadedChaptersById((prev) => {
          if (!(chapterId in prev)) return prev;
          const next = { ...prev };
          delete next[chapterId];
          return next;
        });
        setChapterLoadingIds((prev) => {
          if (!(chapterId in prev)) return prev;
          const next = { ...prev };
          delete next[chapterId];
          return next;
        });
        setChapterErrorsById((prev) => {
          if (!(chapterId in prev)) return prev;
          const next = { ...prev };
          delete next[chapterId];
          return next;
        });
        return;
      }

      setExpandedChapterIds((prev) => ({ ...prev, [chapterId]: true }));
      if (bundleRef.current?.bundle_mode === "slim") {
        void fetchChapterTurns(chapterId);
      }
    },
    [fetchChapterTurns],
  );

  const retryChapter = useCallback(
    (chapterId: string) => {
      setExpandedChapterIds((prev) => ({ ...prev, [chapterId]: true }));
      void fetchChapterTurns(chapterId);
    },
    [fetchChapterTurns],
  );

  const loadEarlierUnchapteredTurns = useCallback(
    async (opts?: { throughTurnId?: string }): Promise<TurnNodeRecord[] | null> => {
      const curr = bundleRef.current;
      if (
        !curr ||
        curr.bundle_mode !== "slim" ||
        !curr.turn_window?.has_more_earlier
      ) {
        return null;
      }
      const throughTurnId = opts?.throughTurnId;
      if (earlierControllerRef.current && !throughTurnId) {
        return null;
      }
      if (earlierControllerRef.current) {
        earlierControllerRef.current.abort();
      }
      const reqSeq = ++earlierReqSeqRef.current;
      const reqCampaignId = curr.campaign.id;
      const beforeTurnId =
        curr.turn_window.oldest_loaded_turn_id ??
        curr.active_branch_turns[0]?.id ??
        undefined;
      const ctrl = new AbortController();
      earlierControllerRef.current = ctrl;
      setIsLoadingEarlier(true);
      setLoadEarlierError(null);

      try {
        const res = await api.getUnchapteredTurnsWindow(reqCampaignId, {
          beforeTurnId,
          limit: getDefaultWindowLimit(),
          throughTurnId,
          signal: ctrl.signal,
        });
        if (
          ctrl.signal.aborted ||
          reqSeq !== earlierReqSeqRef.current ||
          bundleRef.current?.campaign.id !== reqCampaignId
        ) {
          return null;
        }
        setBundle((prev) => {
          if (!prev || prev.campaign.id !== reqCampaignId) return prev;
          const existingIds = new Set(prev.active_branch_turns.map((t) => t.id));
          const prepended = res.turns.filter((t) => !existingIds.has(t.id));
          const nextBranch = [...prepended, ...prev.active_branch_turns];
          const hiddenCount = res.turn_window.hidden_unchaptered_count;
          return {
            ...prev,
            active_branch_turns: nextBranch,
            pov_views_by_turn_id: res.pov_views_by_turn_id
              ? {
                  ...(prev.pov_views_by_turn_id ?? {}),
                  ...res.pov_views_by_turn_id,
                }
              : prev.pov_views_by_turn_id,
            turn_window: {
              unchaptered_total_count: hiddenCount + nextBranch.length,
              loaded_unchaptered_count: nextBranch.length,
              hidden_unchaptered_count: hiddenCount,
              oldest_loaded_turn_id:
                nextBranch[0]?.id ?? res.turn_window.oldest_loaded_turn_id ?? null,
              has_more_earlier: res.turn_window.has_more_earlier,
            },
          };
        });
        return res.turns;
      } catch (err) {
        if (ctrl.signal.aborted || isAbortError(err)) {
          return null;
        }
        if (reqSeq === earlierReqSeqRef.current) {
          setLoadEarlierError(err instanceof Error ? err.message : String(err));
        }
        return null;
      } finally {
        if (earlierControllerRef.current === ctrl) {
          earlierControllerRef.current = null;
        }
        if (reqSeq === earlierReqSeqRef.current) {
          setIsLoadingEarlier(false);
        }
      }
    },
    [setBundle],
  );

  const ensureTurnLoaded = useCallback(
    async (turnId: string): Promise<boolean> => {
      const curr = bundleRef.current;
      if (!curr || !turnId) return false;
      if (curr.active_branch_turns.some((t) => t.id === turnId)) {
        return true;
      }
      const activeNodes = getActiveBranchTreeNodes(curr);
      const chapter = findChapterForTurnIdInTree(activeNodes, curr.chapters, turnId);
      if (chapter) {
        setExpandedChapterIds((prev) =>
          prev[chapter.id] ? prev : { ...prev, [chapter.id]: true },
        );
        if (curr.bundle_mode !== "slim") {
          return true;
        }
        if (loadedRef.current[chapter.id]?.some((t) => t.id === turnId)) {
          return true;
        }
        const turns = await fetchChapterTurns(chapter.id);
        return turns.some((t) => t.id === turnId);
      }

      if (curr.bundle_mode !== "slim" || !curr.turn_window?.has_more_earlier) {
        return curr.active_branch_turns.some((t) => t.id === turnId);
      }
      const loaded = await loadEarlierUnchapteredTurns({ throughTurnId: turnId });
      return Boolean(loaded?.some((t) => t.id === turnId));
    },
    [fetchChapterTurns, loadEarlierUnchapteredTurns],
  );

  const patchLoadedTurn = useCallback((updatedTurn: TurnNodeRecord) => {
    setLoadedChaptersById((prev) => {
      let changed = false;
      const next: Record<string, TurnNodeRecord[]> = {};
      for (const [cid, turns] of Object.entries(prev)) {
        const idx = turns.findIndex((t) => t.id === updatedTurn.id);
        if (idx === -1) {
          next[cid] = turns;
        } else {
          changed = true;
          next[cid] = turns.map((t) =>
            t.id === updatedTurn.id
              ? {
                  ...t,
                  is_bookmarked: updatedTurn.is_bookmarked,
                  user_note: updatedTurn.user_note,
                }
              : t,
          );
        }
      }
      return changed ? next : prev;
    });
  }, []);

  return useMemo(
    () => ({
      expandedChapterIds,
      loadedChaptersById,
      chapterLoadingIds,
      chapterErrorsById,
      isLoadingEarlier,
      loadEarlierError,
      toggleChapter,
      retryChapter,
      loadEarlierUnchapteredTurns,
      ensureTurnLoaded,
      patchLoadedTurn,
      resetAll,
    }),
    [
      expandedChapterIds,
      loadedChaptersById,
      chapterLoadingIds,
      chapterErrorsById,
      isLoadingEarlier,
      loadEarlierError,
      toggleChapter,
      retryChapter,
      loadEarlierUnchapteredTurns,
      ensureTurnLoaded,
      patchLoadedTurn,
      resetAll,
    ],
  );
}
