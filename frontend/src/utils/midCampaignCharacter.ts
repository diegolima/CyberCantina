import type {
  CampaignRecord,
  CharacterRecord,
  CharacterStateSnapshot,
  TurnNodeRecord,
} from "../types";
import { isSyntheticWaypointTurn } from "./fastTravelHelpers";
import { isWorldClockParseable } from "./movementHelpers";
import { getTurnActiveLocationId, type TurnTreeNodeLike } from "./turnTree";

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
  branchTurns: readonly TurnTreeNodeLike[],
  activeLocationId: string
): ContinuousStayInfo | null {
  if (branchTurns.length === 0) return null;
  if (getTurnActiveLocationId(branchTurns[branchTurns.length - 1]) !== activeLocationId) {
    return null;
  }
  const suffix: TurnTreeNodeLike[] = [];
  for (let i = branchTurns.length - 1; i >= 0; i -= 1) {
    const turn = branchTurns[i];
    if (getTurnActiveLocationId(turn) !== activeLocationId) {
      break;
    }
    suffix.push(turn);
  }
  suffix.reverse();
  const playableTurns = suffix.filter((t) => !isSyntheticWaypointTurn(t));
  if (playableTurns.length === 0) {
    return null;
  }
  const earliest = playableTurns[0];
  return {
    startTurnId: earliest.id,
    startDepth: earliest.depth_index,
    turnCount: playableTurns.length,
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

/** Return true when `char` has a saved default routine matching `campaignWorldId` on a clocked world. */
export function isCharEligibleForDefaultRoutine(
  char: CharacterRecord | null,
  campaignWorldId: string,
  worldTimestamp?: string | null
): boolean {
  return Boolean(
    char &&
      char.world_id === campaignWorldId &&
      char.default_routine?.routine_entries?.length &&
      isWorldClockParseable(worldTimestamp)
  );
}
