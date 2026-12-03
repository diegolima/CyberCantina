import type {
  CampaignRecord,
  CharacterRecord,
  CharacterStateSnapshot,
  TurnNodeRecord,
} from "../types";

export interface ContinuousStayInfo {
  startTurnId: string;
  startDepth: number;
  turnCount: number;
}

/**
 * Walk backward along the active branch from the leaf turn to find the earliest
 * unbroken turn where `active_location_id` matched `activeLocationId`.
 */
export function computeContinuousStayInfo(
  branchTurns: readonly TurnNodeRecord[],
  activeLocationId: string
): ContinuousStayInfo | null {
  if (branchTurns.length === 0) return null;
  let earliestIdx = branchTurns.length - 1;
  if (branchTurns[earliestIdx].world_snapshot.active_location_id !== activeLocationId) {
    return null;
  }
  while (
    earliestIdx > 0 &&
    branchTurns[earliestIdx - 1].world_snapshot.active_location_id === activeLocationId
  ) {
    earliestIdx -= 1;
  }
  const earliest = branchTurns[earliestIdx];
  return {
    startTurnId: earliest.id,
    startDepth: earliest.depth_index,
    turnCount: branchTurns.length - earliestIdx,
  };
}

/**
 * Filter library characters down to those eligible to be added mid-campaign:
 * excludes archived (`pending_deletion`) characters and characters already active on the branch.
 */
export function getEligibleAddCharacters(
  allCharacters: readonly CharacterRecord[],
  activeCharacterStates: Readonly<Record<string, CharacterStateSnapshot>> | undefined
): CharacterRecord[] {
  const activeIds = new Set(Object.keys(activeCharacterStates ?? {}));
  return allCharacters.filter((c) => !c.pending_deletion && !activeIds.has(c.id));
}

/**
 * Return true strictly when `characterId` was added on `leafTurn` and can be undo-removed
 * before any subsequent turn advances.
 */
export function canUndoLeafAddedCharacter(
  characterId: string,
  state: CharacterStateSnapshot | undefined | null,
  campaign: Pick<CampaignRecord, "character_id"> | undefined | null,
  leafTurn: Pick<TurnNodeRecord, "id" | "actor_id"> | undefined | null
): boolean {
  if (!state || !campaign || !leafTurn) return false;
  if (characterId === campaign.character_id) return false;
  if (leafTurn.actor_id === characterId) return false;
  return state.join_meta?.joined_at_turn_id === leafTurn.id;
}
