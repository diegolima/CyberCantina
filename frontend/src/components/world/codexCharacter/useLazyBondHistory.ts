import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type {
  CharacterBondHistoryPoint,
  CharacterStateSnapshot,
  TurnNodeRecord,
} from "../../../types";
import {
  extractBondHistorySeries,
  type RelationalHistoryPoint,
} from "./relationalHistory";

export interface UseLazyBondHistoryParams {
  campaignId?: string;
  characterId: string;
  isSlimBundle?: boolean;
  hasExpandedBond: boolean;
  activeBranchTurns?: readonly TurnNodeRecord[];
  currentState: CharacterStateSnapshot;
}

function mapBondHistoryPoint(pt: CharacterBondHistoryPoint): RelationalHistoryPoint {
  return {
    turnId: pt.turn_id,
    depthIndex: pt.depth_index,
    warmth: pt.warmth,
    trust: pt.trust,
    respect: pt.respect,
    power: pt.power,
    grievance: pt.grievance,
    obligation: pt.obligation,
    episodicNote: pt.episodic_note,
  };
}

/**
 * Fetches full turn-by-turn bond history series on demand for slim bundles
 * when the user expands a relational bond card in CampaignCharacterStateTab.
 */
export function useLazyBondHistory({
  campaignId,
  characterId,
  isSlimBundle = false,
  hasExpandedBond,
  activeBranchTurns = [],
  currentState,
}: UseLazyBondHistoryParams) {
  const [seriesByTarget, setSeriesByTarget] = useState<Record<
    string,
    RelationalHistoryPoint[]
  > | null>(null);
  const [isLoadingBondHistory, setIsLoadingBondHistory] = useState(false);
  const [bondHistoryError, setBondHistoryError] = useState<string | null>(null);
  const [retrySeq, setRetrySeq] = useState(0);

  const fetchedKeyRef = useRef<string | null>(null);
  const targetKey =
    isSlimBundle && campaignId ? `${campaignId}:${characterId}` : null;

  useEffect(() => {
    fetchedKeyRef.current = null;
    setSeriesByTarget(null);
    setBondHistoryError(null);
    setIsLoadingBondHistory(false);
  }, [targetKey]);

  useEffect(() => {
    if (!targetKey || !campaignId || !hasExpandedBond) return;
    if (fetchedKeyRef.current === `${targetKey}:${retrySeq}`) return;

    const ctrl = new AbortController();
    setIsLoadingBondHistory(true);
    setBondHistoryError(null);

    api
      .getCharacterBondHistory(campaignId, characterId, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const mapped: Record<string, RelationalHistoryPoint[]> = {};
        for (const [target, pts] of Object.entries(res.series_by_target)) {
          mapped[target] = pts.map(mapBondHistoryPoint);
        }
        fetchedKeyRef.current = `${targetKey}:${retrySeq}`;
        setSeriesByTarget(mapped);
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        setBondHistoryError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) {
          setIsLoadingBondHistory(false);
        }
      });

    return () => {
      ctrl.abort();
    };
  }, [targetKey, campaignId, characterId, hasExpandedBond, retrySeq]);

  const retryBondHistory = useCallback(() => {
    fetchedKeyRef.current = null;
    setRetrySeq((n) => n + 1);
  }, []);

  const getPointsForTarget = useCallback(
    (targetId: string): RelationalHistoryPoint[] => {
      if (seriesByTarget) {
        return seriesByTarget[targetId] ?? [];
      }
      return extractBondHistorySeries({
        characterId,
        targetId,
        activeBranchTurns,
        currentState,
      });
    },
    [seriesByTarget, characterId, activeBranchTurns, currentState],
  );

  return {
    isLoadingBondHistory,
    bondHistoryError,
    retryBondHistory,
    getPointsForTarget,
  };
}
