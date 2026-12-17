import { useCallback, useEffect, useMemo, useState } from "react";
import type React from "react";
import type {
  CampaignStateBundle,
  CampaignTurnSendOptions,
  WorldRecord,
} from "../../types";
import {
  buildQuickExitTurnPayload,
  buildTravelToTurnPayload,
  loadFastMoveExitsPreference,
  subscribeFastMoveExitsPreference,
} from "../../utils/fastTravelHelpers";
import {
  computeFastTravelReachabilityMap,
  resolveOriginFastTravelBlockReason,
} from "../../utils/fastTravelRouting";
import {
  resolveMapMoveAction,
  type MapMoveController,
  type ResolvedMapMoveAction,
} from "../../utils/mapMovementResolver";

export interface DispatchResolvedMapMoveParams {
  targetLocationId: string;
  coLocatedPartyNpcIds: readonly string[];
  isMoveBusy: boolean;
  onSendTurn?: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  resolveAction: (targetLocationId: string) => ResolvedMapMoveAction | null;
  fromFullMap?: boolean;
  fullMapDirty: boolean;
  forceCloseFullMap: () => void;
  requestFullMapClose: () => void;
  pendingFullMapAfterCloseRef: React.MutableRefObject<(() => void) | null>;
}

/**
 * Dispatch a resolved map movement turn and handle Full Map auto-close / dirty-edit guard.
 */
export function dispatchResolvedMapMove({
  targetLocationId,
  coLocatedPartyNpcIds,
  isMoveBusy,
  onSendTurn,
  resolveAction,
  fromFullMap = false,
  fullMapDirty,
  forceCloseFullMap,
  requestFullMapClose,
  pendingFullMapAfterCloseRef,
}: DispatchResolvedMapMoveParams): boolean {
  if (isMoveBusy || !onSendTurn) return false;
  const action = resolveAction(targetLocationId);
  if (!action || !action.canExecute) return false;

  const hasCoLocatedParty = coLocatedPartyNpcIds.length > 0;
  let payload: CampaignTurnSendOptions | null = null;
  if (action.kind === "distant_fast_travel" && action.fastTravelTargetId) {
    payload = buildTravelToTurnPayload({
      targetLocationId: action.fastTravelTargetId,
      destinationName: action.fastTravelDestinationName || "destination",
      hasCoLocatedParty,
    });
  } else if (
    (action.kind === "adjacent" || action.kind === "distant_step") &&
    action.neighbor
  ) {
    payload = buildQuickExitTurnPayload({
      nb: action.neighbor,
      hasCoLocatedParty,
      canFastTravel: Boolean(action.canFastMove),
      towardDestinationName: action.towardDestinationName ?? null,
    });
  }
  if (!payload) return false;

  const dispatchTurn = () => {
    void onSendTurn(payload);
  };

  if (fromFullMap) {
    if (!fullMapDirty) {
      forceCloseFullMap();
      dispatchTurn();
      return true;
    }
    pendingFullMapAfterCloseRef.current = dispatchTurn;
    requestFullMapClose();
    return true;
  }

  dispatchTurn();
  return true;
}

export interface UseInspectorMapMovementParams {
  bundle: CampaignStateBundle;
  world: WorldRecord;
  coLocatedPartyNpcIds: readonly string[];
  isTurnBusy: boolean;
  isEditingTurn: boolean;
  onSendTurn?: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  fullMapDirty: boolean;
  requestFullMapClose: () => void;
  forceCloseFullMap: () => void;
  pendingFullMapAfterCloseRef: React.MutableRefObject<(() => void) | null>;
}

/**
 * Shared map movement controller for Minimap previews, Minimap cluster rows,
 * Full Map drawer, and Full Map mobile peek bar.
 */
export function useInspectorMapMovement({
  bundle,
  world,
  coLocatedPartyNpcIds,
  isTurnBusy,
  isEditingTurn,
  onSendTurn,
  fullMapDirty,
  requestFullMapClose,
  forceCloseFullMap,
  pendingFullMapAfterCloseRef,
}: UseInspectorMapMovementParams): MapMoveController {
  const [fastMoveEnabled, setFastMoveEnabled] = useState<boolean>(() =>
    loadFastMoveExitsPreference()
  );
  useEffect(() => subscribeFastMoveExitsPreference(setFastMoveEnabled), []);

  const travelReachability = useMemo(
    () =>
      computeFastTravelReachabilityMap({
        bundle,
        world,
        coLocatedPartyNpcIds,
      }),
    [bundle, world, coLocatedPartyNpcIds]
  );

  const travelUnavailableReason = useMemo(
    () =>
      resolveOriginFastTravelBlockReason({
        bundle,
        world,
        coLocatedPartyNpcIds,
        isEditingTurn,
      }),
    [bundle, world, coLocatedPartyNpcIds, isEditingTurn]
  );

  const isMoveBusy = Boolean(isTurnBusy || isEditingTurn || !onSendTurn);

  const resolveAction = useCallback(
    (targetLocationId: string) =>
      resolveMapMoveAction({
        bundle,
        world,
        targetLocationId,
        coLocatedPartyNpcIds,
        fastMoveEnabled,
        isEditingTurn,
        travelUnavailableReason,
        reachability: travelReachability,
      }),
    [
      bundle,
      world,
      coLocatedPartyNpcIds,
      fastMoveEnabled,
      isEditingTurn,
      travelUnavailableReason,
      travelReachability,
    ]
  );

  const executeMove = useCallback(
    (targetLocationId: string, opts?: { fromFullMap?: boolean }) => {
      dispatchResolvedMapMove({
        targetLocationId,
        coLocatedPartyNpcIds,
        isMoveBusy,
        onSendTurn,
        resolveAction,
        fromFullMap: Boolean(opts?.fromFullMap),
        fullMapDirty,
        forceCloseFullMap,
        requestFullMapClose,
        pendingFullMapAfterCloseRef,
      });
    },
    [
      coLocatedPartyNpcIds,
      isMoveBusy,
      onSendTurn,
      resolveAction,
      fullMapDirty,
      forceCloseFullMap,
      pendingFullMapAfterCloseRef,
      requestFullMapClose,
    ]
  );

  return useMemo(
    () => ({
      resolveAction,
      executeMove,
      isMoveBusy,
    }),
    [resolveAction, executeMove, isMoveBusy]
  );
}
