import {
  type CampaignStateBundle,
  type NeighborLocationView,
  type PartyRecord,
  type WorldStateSnapshot,
} from "../types";
import {
  filterOutControlledMemberIds,
  isControlledParty,
  type PovActorContext,
} from "./actorIdentity";

export function getActiveParties(
  source?:
    | Pick<CampaignStateBundle, "current_world_snapshot">
    | Pick<WorldStateSnapshot, "parties">
    | PartyRecord[]
    | null
): PartyRecord[] {
  if (!source) return [];
  if (Array.isArray(source)) return source;
  if ("current_world_snapshot" in source) {
    return source.current_world_snapshot?.parties ?? [];
  }
  return source.parties ?? [];
}

export function getPlayerParty(
  parties: PartyRecord[],
  povContext?: PovActorContext
): PartyRecord | null {
  return parties.find((p) => isControlledParty(p, povContext)) ?? null;
}

export function getNpcOnlyParties(
  parties: PartyRecord[],
  povContext?: PovActorContext
): PartyRecord[] {
  return parties.filter((p) => !isControlledParty(p, povContext));
}

export function getCharacterParty(
  parties: PartyRecord[],
  characterId: string
): PartyRecord | null {
  return parties.find((p) => p.member_ids.includes(characterId)) ?? null;
}

export function getCoLocatedPlayerPartyNpcs(
  parties: PartyRecord[],
  activeLocationId: string,
  povContext?: PovActorContext
): string[] {
  const playerParty = getPlayerParty(parties, povContext);
  if (!playerParty || playerParty.location_id !== activeLocationId) {
    return [];
  }
  return filterOutControlledMemberIds(playerParty.member_ids, povContext);
}

export function formatQuickExitMessage(
  nb: Pick<NeighborLocationView, "direction_label" | "destination">,
  hasCoLocatedParty: boolean,
  towardDestinationName?: string | null
): string {
  const dir = nb.direction_label.toLowerCase();
  const toward = towardDestinationName?.trim();
  if (toward && toward !== nb.destination.name) {
    return hasCoLocatedParty
      ? `Let's head through the ${dir} into ${nb.destination.name}, making our way toward ${toward}.`
      : `I head through the ${dir} into ${nb.destination.name}, making my way toward ${toward}.`;
  }
  return hasCoLocatedParty
    ? `Let's head through the ${dir} into ${nb.destination.name}.`
    : `I head through the ${dir} into ${nb.destination.name}.`;
}

export function getLocationOverridePrimaryLabel(hasCoLocatedParty: boolean): string {
  return hasCoLocatedParty ? "Move Party Here" : "Move Scene Here (Override)";
}
