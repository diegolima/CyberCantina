import React, { useId, useRef } from "react";
import { useModalDialog } from "../../hooks/useModalDialog";
import type {
  CampaignStateBundle,
  Phase4TurnProgress,
  TurnInspectionDetailResponse,
  TurnNodeRecord,
} from "../../types";
import { findTurnInLoadedCampaign } from "../chat/hooks/useLazyTurnInspection";
import type { ActiveAgentModalTarget } from "./agentChanges/agentChangesShared";
import { ClerkChangesModalView } from "./agentChanges/ClerkChangesModalView";
import { CharacterChangesModalView } from "./agentChanges/CharacterChangesModalView";

export type { ActiveAgentModalTarget } from "./agentChanges/agentChangesShared";

export interface AgentChangesModalProps {
  target: ActiveAgentModalTarget;
  bundle: CampaignStateBundle;
  loadedChaptersById?: Record<string, TurnNodeRecord[]>;
  turnDetail?: TurnInspectionDetailResponse | null;
  isLoadingDetail?: boolean;
  detailError?: string | null;
  onRetryDetail?: () => void;
  turnProgress?: Phase4TurnProgress | null;
  onClose: () => void;
}

export const AgentChangesModal: React.FC<AgentChangesModalProps> = ({
  target,
  bundle,
  loadedChaptersById,
  turnDetail,
  isLoadingDetail = false,
  detailError = null,
  onRetryDetail,
  turnProgress,
  onClose,
}) => {
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose,
    dialogRef,
  });

  const isClerk = target.agentKey === "clerk";
  const loadedTurn = findTurnInLoadedCampaign(
    target.turnId,
    bundle,
    loadedChaptersById,
  );
  const turn = turnDetail?.turn.id === target.turnId ? turnDetail.turn : loadedTurn;

  const parentTurn = turn?.parent_turn_id
    ? findTurnInLoadedCampaign(turn.parent_turn_id, bundle, loadedChaptersById) ?? null
    : null;
  const parentWorldSnapshot =
    turnDetail?.parent_world_snapshot ?? parentTurn?.world_snapshot ?? null;
  const parentCharacterStates =
    turnDetail?.parent_character_states ?? parentTurn?.character_states ?? null;

  const isReconciled = Boolean(turn?.post_turn) || turnProgress?.isComplete === true;
  const progressAgent = turnProgress?.agents?.[target.agentKey];

  const commonProps = {
    target,
    bundle,
    turn,
    parentTurn,
    parentWorldSnapshot,
    parentCharacterStates,
    isLoadingDetail,
    detailError,
    onRetryDetail,
    isReconciled,
    progressAgent,
    turnProgress,
    dialogRef,
    titleId,
    onClose,
  };

  const viewKey = `${target.turnId}:${target.agentKey}`;

  if (isClerk) {
    return <ClerkChangesModalView key={viewKey} {...commonProps} />;
  }

  return <CharacterChangesModalView key={viewKey} {...commonProps} />;
};
