import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type {
  CampaignStateBundle,
  TurnInspectionDetailResponse,
  TurnNodeRecord,
} from "../../../types";

/**
 * Look up a turn across active branch window, currently expanded lazy chapters, and legacy all_turn_nodes.
 */
export function findTurnInLoadedCampaign(
  turnId: string | null | undefined,
  bundle: CampaignStateBundle | null | undefined,
  loadedChaptersById?: Record<string, TurnNodeRecord[]>,
): TurnNodeRecord | undefined {
  if (!turnId || !bundle) return undefined;
  const branchHit = bundle.active_branch_turns.find((t) => t.id === turnId);
  if (branchHit) return branchHit;
  if (loadedChaptersById) {
    for (const turns of Object.values(loadedChaptersById)) {
      const chHit = turns.find((t) => t.id === turnId);
      if (chHit) return chHit;
    }
  }
  return bundle.all_turn_nodes.find((t) => t.id === turnId);
}

/**
 * Fetch and temporarily cache full turn inspection payloads (including parent snapshots)
 * for slimmed historical turns, releasing state automatically on unmount or clear.
 */
export function useLazyTurnInspection(campaignId: string | null | undefined) {
  const [detailsByTurnId, setDetailsByTurnId] = useState<
    Record<string, TurnInspectionDetailResponse>
  >({});
  const [loadingByTurnId, setLoadingByTurnId] = useState<Record<string, boolean>>({});
  const [errorsByTurnId, setErrorsByTurnId] = useState<Record<string, string>>({});
  const controllersRef = useRef<Record<string, AbortController>>({});
  const detailsRef = useRef(detailsByTurnId);
  detailsRef.current = detailsByTurnId;

  useEffect(() => {
    const controllers = controllersRef.current;
    return () => {
      Object.values(controllers).forEach((ctrl) => ctrl.abort());
    };
  }, []);

  useEffect(() => {
    Object.values(controllersRef.current).forEach((ctrl) => ctrl.abort());
    controllersRef.current = {};
    setDetailsByTurnId({});
    setLoadingByTurnId({});
    setErrorsByTurnId({});
  }, [campaignId]);

  const loadDetail = useCallback(
    async (turnId: string): Promise<TurnInspectionDetailResponse | null> => {
      if (!campaignId || !turnId) return null;
      if (detailsRef.current[turnId]) return detailsRef.current[turnId];
      controllersRef.current[turnId]?.abort();
      const ctrl = new AbortController();
      controllersRef.current[turnId] = ctrl;
      setLoadingByTurnId((prev) => ({ ...prev, [turnId]: true }));
      setErrorsByTurnId((prev) => {
        if (!(turnId in prev)) return prev;
        const next = { ...prev };
        delete next[turnId];
        return next;
      });
      try {
        const detail = await api.getTurnInspectionDetail(campaignId, turnId, ctrl.signal);
        if (ctrl.signal.aborted) return null;
        setDetailsByTurnId((prev) => ({ ...prev, [turnId]: detail }));
        return detail;
      } catch (err) {
        if (ctrl.signal.aborted) return null;
        const msg = err instanceof Error ? err.message : String(err);
        setErrorsByTurnId((prev) => ({ ...prev, [turnId]: msg }));
        return null;
      } finally {
        if (controllersRef.current[turnId] === ctrl) {
          delete controllersRef.current[turnId];
          setLoadingByTurnId((prev) => {
            if (!(turnId in prev)) return prev;
            const next = { ...prev };
            delete next[turnId];
            return next;
          });
        }
      }
    },
    [campaignId],
  );

  const clearDetail = useCallback((turnId?: string) => {
    if (!turnId) {
      Object.values(controllersRef.current).forEach((ctrl) => ctrl.abort());
      controllersRef.current = {};
      setDetailsByTurnId({});
      setLoadingByTurnId({});
      setErrorsByTurnId({});
      return;
    }
    controllersRef.current[turnId]?.abort();
    delete controllersRef.current[turnId];
    setDetailsByTurnId((prev) => {
      if (!(turnId in prev)) return prev;
      const next = { ...prev };
      delete next[turnId];
      return next;
    });
  }, []);

  return {
    detailsByTurnId,
    loadingByTurnId,
    errorsByTurnId,
    loadDetail,
    clearDetail,
  };
}

export interface UseChatTurnInspectionParams {
  bundle: CampaignStateBundle;
  loadedChaptersById?: Record<string, TurnNodeRecord[]>;
  activeAgentTurnId: string | null;
  inspectedTelemetryTurnId: string | null;
  isContextHealthOpen: boolean;
  openMemoryIds: Record<string, boolean>;
  toggleMemoriesBase: (turnId: string) => void;
}

/**
 * Coordinates lazy turn inspection fetches and cleanup for AgentChangesModal,
 * ContextHealthModal, and slim turn recalled-memory drawers inside ChatStage.
 */
export function useChatTurnInspection({
  bundle,
  loadedChaptersById,
  activeAgentTurnId,
  inspectedTelemetryTurnId,
  isContextHealthOpen,
  openMemoryIds,
  toggleMemoriesBase,
}: UseChatTurnInspectionParams) {
  const inspection = useLazyTurnInspection(bundle.campaign.id);
  const { detailsByTurnId, loadingByTurnId, errorsByTurnId, loadDetail, clearDetail } =
    inspection;

  const bundleRef = useRef(bundle);
  bundleRef.current = bundle;
  const loadedChaptersRef = useRef(loadedChaptersById);
  loadedChaptersRef.current = loadedChaptersById;
  const openMemoryIdsRef = useRef(openMemoryIds);
  openMemoryIdsRef.current = openMemoryIds;

  // Trigger detail fetch for AgentChangesModal when opening a slim turn, and clear on close
  const prevAgentTurnRef = useRef<string | null>(null);
  useEffect(() => {
    const prevId = prevAgentTurnRef.current;
    prevAgentTurnRef.current = activeAgentTurnId;
    if (
      prevId &&
      prevId !== activeAgentTurnId &&
      prevId !== inspectedTelemetryTurnId &&
      !openMemoryIdsRef.current[prevId]
    ) {
      clearDetail(prevId);
    }
    if (!activeAgentTurnId) return;
    const raw = findTurnInLoadedCampaign(
      activeAgentTurnId,
      bundleRef.current,
      loadedChaptersRef.current,
    );
    if (raw?.is_slim) {
      void loadDetail(activeAgentTurnId);
    }
  }, [activeAgentTurnId, inspectedTelemetryTurnId, loadDetail, clearDetail]);

  // Trigger detail fetch for ContextHealthModal on slim turns, and clear on close
  const activeHealthTurnId = isContextHealthOpen ? inspectedTelemetryTurnId : null;
  const prevHealthTurnRef = useRef<string | null>(null);
  useEffect(() => {
    const prevId = prevHealthTurnRef.current;
    prevHealthTurnRef.current = activeHealthTurnId;
    if (
      prevId &&
      prevId !== activeHealthTurnId &&
      prevId !== activeAgentTurnId &&
      !openMemoryIdsRef.current[prevId]
    ) {
      clearDetail(prevId);
    }
    if (!activeHealthTurnId) return;
    const raw = findTurnInLoadedCampaign(
      activeHealthTurnId,
      bundleRef.current,
      loadedChaptersRef.current,
    );
    if (raw?.is_slim) {
      void loadDetail(activeHealthTurnId);
    }
  }, [activeHealthTurnId, activeAgentTurnId, loadDetail, clearDetail]);

  const activeAgentTurnIdRef = useRef(activeAgentTurnId);
  activeAgentTurnIdRef.current = activeAgentTurnId;
  const activeHealthTurnIdRef = useRef(activeHealthTurnId);
  activeHealthTurnIdRef.current = activeHealthTurnId;

  const handleToggleMemories = useCallback(
    (turnId: string) => {
      const wasOpen = Boolean(openMemoryIdsRef.current[turnId]);
      toggleMemoriesBase(turnId);
      if (wasOpen) {
        if (
          turnId !== activeAgentTurnIdRef.current &&
          turnId !== activeHealthTurnIdRef.current
        ) {
          clearDetail(turnId);
        }
        return;
      }
      const raw = findTurnInLoadedCampaign(
        turnId,
        bundleRef.current,
        loadedChaptersRef.current,
      );
      if (
        raw?.is_slim &&
        raw.recalled_items.length === 0 &&
        (raw.recalled_items_count ?? 0) > 0
      ) {
        void loadDetail(turnId);
      }
    },
    [toggleMemoriesBase, loadDetail, clearDetail],
  );

  const resolveModalTelemetryTurn = (
    fallback: TurnNodeRecord | null | undefined,
  ): TurnNodeRecord | null | undefined => {
    if (!inspectedTelemetryTurnId) return fallback;
    const hydrated = detailsByTurnId[inspectedTelemetryTurnId]?.turn;
    if (hydrated) return hydrated;
    return (
      findTurnInLoadedCampaign(
        inspectedTelemetryTurnId,
        bundle,
        loadedChaptersById,
      ) ?? fallback
    );
  };

  return {
    detailsByTurnId,
    loadingByTurnId,
    errorsByTurnId,
    loadDetail,
    clearDetail,
    handleToggleMemories,
    resolveModalTelemetryTurn,
  };
}
