import { useCallback, useState } from "react";
import { api } from "../api";
import type {
  CampaignStateBundle,
  EdgeBranchLockUpdatePayload,
  MovementLinkOverride,
} from "../types";

export type { EdgeBranchLockUpdatePayload };

export interface UseSpatialAccessActionsParams {
  campaignId: string | undefined;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
}

export function useSpatialAccessActions({
  campaignId,
  setBundle,
}: UseSpatialAccessActionsParams) {
  const [isUpdatingAccess, setIsUpdatingAccess] = useState(false);
  const [accessActionError, setAccessActionError] = useState<string | null>(null);

  const handleUpdateEdgeBranchLock = useCallback(
    async (edgeId: string, payload: EdgeBranchLockUpdatePayload): Promise<CampaignStateBundle | null> => {
      if (!campaignId) return null;
      setIsUpdatingAccess(true);
      setAccessActionError(null);
      try {
        const next = await api.updateCampaignEdgeBranchLock(campaignId, edgeId, payload);
        setBundle(next);
        return next;
      } catch (err: unknown) {
        const msg = err instanceof Error ? err.message : "Failed to update branch lock state.";
        setAccessActionError(msg);
        return null;
      } finally {
        setIsUpdatingAccess(false);
      }
    },
    [campaignId, setBundle]
  );

  const handleUpdatePlayerAccess = useCallback(
    async (playerBypassBlockedLinks: MovementLinkOverride[]): Promise<CampaignStateBundle | null> => {
      if (!campaignId) return null;
      setIsUpdatingAccess(true);
      setAccessActionError(null);
      try {
        const next = await api.updateCampaignPlayerAccess(campaignId, playerBypassBlockedLinks);
        setBundle(next);
        return next;
      } catch (err: unknown) {
        const msg = err instanceof Error ? err.message : "Failed to update player standing access.";
        setAccessActionError(msg);
        return null;
      } finally {
        setIsUpdatingAccess(false);
      }
    },
    [campaignId, setBundle]
  );

  return {
    isUpdatingAccess,
    accessActionError,
    setAccessActionError,
    handleUpdateEdgeBranchLock,
    handleUpdatePlayerAccess,
  };
}
