import React, { useId, useRef } from "react";
import { useModalDialog } from "../../hooks/useModalDialog";
import type { CampaignStateBundle, Phase4TurnProgress } from "../../types";
import type { ActiveAgentModalTarget } from "./agentChanges/agentChangesShared";
import { ClerkChangesModalView } from "./agentChanges/ClerkChangesModalView";
import { CharacterChangesModalView } from "./agentChanges/CharacterChangesModalView";

export type { ActiveAgentModalTarget } from "./agentChanges/agentChangesShared";

export interface AgentChangesModalProps {
  target: ActiveAgentModalTarget;
  bundle: CampaignStateBundle;
  turnProgress?: Phase4TurnProgress | null;
  onClose: () => void;
}

export const AgentChangesModal: React.FC<AgentChangesModalProps> = ({
  target,
  bundle,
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
  const turn =
    bundle.all_turn_nodes.find((t) => t.id === target.turnId) ||
    bundle.active_branch_turns.find((t) => t.id === target.turnId);

  const parentTurn = turn?.parent_turn_id
    ? bundle.all_turn_nodes.find((t) => t.id === turn.parent_turn_id)
    : null;

  const isReconciled = Boolean(turn?.post_turn) || turnProgress?.isComplete === true;
  const progressAgent = turnProgress?.agents?.[target.agentKey];

  const commonProps = {
    target,
    bundle,
    turn,
    parentTurn,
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
