import type {
  CampaignRecord,
  CharacterStateSnapshot,
  EdgeBranchLockUpdatePayload,
  ItemInstance,
  LocationEdge,
  MovementLinkOverride,
  PartyRecord,
  PersonaItemInstance,
  PersonaRecord,
  PersonaTurnStateSnapshot,
} from "../types";
import {
  isControlledActorId,
  isControlledParty,
  resolveActivePovActorId,
  resolveActorBypassBlockedLinks,
  type PovActorContext,
} from "./actorIdentity";

export type EdgeAccessStatus =
  | "open"
  | "branch_unlocked"
  | "accessible_item"
  | "accessible_clearance"
  | "accessible_escort"
  | "blocked";

export interface EdgeAccessResolution {
  status: EdgeAccessStatus;
  effectiveBlocked: boolean;
  traversable: boolean;
  viaItemName: string | null;
  grantSource: "branch" | "item" | "clearance" | "escort" | null;
  tooltipLabel: string;
}

export type AccessCapableItem = Pick<ItemInstance | PersonaItemInstance, "name" | "unlocks_links">;

export function directedEdgeKey(fromLocationId: string, toLocationId: string): string {
  return `${fromLocationId}->${toLocationId}`;
}

export function overrideMatchesEdge(
  fromLocationId: string,
  toLocationId: string,
  overrides: readonly MovementLinkOverride[] | undefined | null
): boolean {
  if (!overrides || overrides.length === 0) return false;
  for (const ov of overrides) {
    if (ov.from_location_id === fromLocationId && ov.to_location_id === toLocationId) {
      return true;
    }
    if (
      ov.bidirectional !== false &&
      ov.from_location_id === toLocationId &&
      ov.to_location_id === fromLocationId
    ) {
      return true;
    }
  }
  return false;
}

export function resolveEffectiveEdgeBlocked(
  fromLocationId: string,
  toLocationId: string,
  baseIsBlocked: boolean,
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null
): boolean {
  if (edgeBlockOverrides) {
    const key = directedEdgeKey(fromLocationId, toLocationId);
    if (Object.prototype.hasOwnProperty.call(edgeBlockOverrides, key)) {
      return Boolean(edgeBlockOverrides[key]);
    }
  }
  return Boolean(baseIsBlocked);
}

export function collectItemUnlockOverrides(
  items: readonly AccessCapableItem[] | undefined | null
): MovementLinkOverride[] {
  if (!items || items.length === 0) return [];
  const merged = new Map<string, MovementLinkOverride>();
  for (const item of items) {
    for (const ov of item.unlocks_links ?? []) {
      if (!ov.from_location_id || !ov.to_location_id) continue;
      if (ov.from_location_id === ov.to_location_id) continue;
      const key = `${ov.from_location_id}::${ov.to_location_id}`;
      const existing = merged.get(key);
      const bidi = ov.bidirectional !== false;
      if (existing) {
        if (bidi && existing.bidirectional === false) {
          merged.set(key, { ...existing, bidirectional: true });
        }
      } else {
        merged.set(key, {
          from_location_id: ov.from_location_id,
          to_location_id: ov.to_location_id,
          bidirectional: bidi,
        });
      }
    }
  }
  return Array.from(merged.values());
}

export function findMatchingUnlockItemName(
  fromLocationId: string,
  toLocationId: string,
  items: readonly AccessCapableItem[] | undefined | null
): string | null {
  if (!items || items.length === 0) return null;
  for (const item of items) {
    if (overrideMatchesEdge(fromLocationId, toLocationId, item.unlocks_links)) {
      return item.name;
    }
  }
  return null;
}

export function resolveActorEdgeAccess(params: {
  fromLocationId: string;
  toLocationId: string;
  baseIsBlocked: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  actorItems?: readonly AccessCapableItem[];
  actorBypassLinks?: readonly MovementLinkOverride[];
  escortItems?: readonly AccessCapableItem[];
  escortBypassLinks?: readonly MovementLinkOverride[];
}): EdgeAccessResolution {
  const {
    fromLocationId,
    toLocationId,
    baseIsBlocked,
    edgeBlockOverrides,
    actorItems = [],
    actorBypassLinks = [],
    escortItems = [],
    escortBypassLinks = [],
  } = params;

  const effectiveBlocked = resolveEffectiveEdgeBlocked(
    fromLocationId,
    toLocationId,
    baseIsBlocked,
    edgeBlockOverrides
  );
  if (!effectiveBlocked) {
    if (baseIsBlocked) {
      return {
        status: "branch_unlocked",
        effectiveBlocked: false,
        traversable: true,
        viaItemName: null,
        grantSource: "branch",
        tooltipLabel: "Branch-Unlocked",
      };
    }
    return {
      status: "open",
      effectiveBlocked: false,
      traversable: true,
      viaItemName: null,
      grantSource: null,
      tooltipLabel: "Open",
    };
  }

  const matchedItem = findMatchingUnlockItemName(fromLocationId, toLocationId, actorItems);
  if (matchedItem !== null) {
    return {
      status: "accessible_item",
      effectiveBlocked: true,
      traversable: true,
      viaItemName: matchedItem,
      grantSource: "item",
      tooltipLabel: `Accessible via ${matchedItem}`,
    };
  }

  if (overrideMatchesEdge(fromLocationId, toLocationId, actorBypassLinks)) {
    return {
      status: "accessible_clearance",
      effectiveBlocked: true,
      traversable: true,
      viaItemName: null,
      grantSource: "clearance",
      tooltipLabel: "Accessible (Clearance)",
    };
  }

  const escortItem = findMatchingUnlockItemName(fromLocationId, toLocationId, escortItems);
  if (
    escortItem !== null ||
    overrideMatchesEdge(fromLocationId, toLocationId, escortBypassLinks)
  ) {
    return {
      status: "accessible_escort",
      effectiveBlocked: true,
      traversable: true,
      viaItemName: escortItem,
      grantSource: "escort",
      tooltipLabel: escortItem ? `Accessible (Escort: ${escortItem})` : "Accessible (Escort)",
    };
  }

  return {
    status: "blocked",
    effectiveBlocked: true,
    traversable: false,
    viaItemName: null,
    grantSource: null,
    tooltipLabel: "Blocked",
  };
}

export function resolvePlayerMapEdgeAccess(params: {
  fromLocationId: string;
  toLocationId: string;
  baseIsBlocked: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  playerItems?: readonly AccessCapableItem[];
  playerBypassLinks?: readonly MovementLinkOverride[];
  activePartyEscortItems?: readonly AccessCapableItem[];
  activePartyEscortBypassLinks?: readonly MovementLinkOverride[];
}): EdgeAccessResolution {
  return resolveActorEdgeAccess({
    fromLocationId: params.fromLocationId,
    toLocationId: params.toLocationId,
    baseIsBlocked: params.baseIsBlocked,
    edgeBlockOverrides: params.edgeBlockOverrides,
    actorItems: params.playerItems ?? [],
    actorBypassLinks: params.playerBypassLinks ?? [],
    escortItems: params.activePartyEscortItems ?? [],
    escortBypassLinks: params.activePartyEscortBypassLinks ?? [],
  });
}

export function applyEdgeBlockOverrides(
  edges: readonly LocationEdge[],
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null
): LocationEdge[] {
  if (!edgeBlockOverrides || Object.keys(edgeBlockOverrides).length === 0) {
    return [...edges];
  }
  return edges.map((edge) => {
    const eff = resolveEffectiveEdgeBlocked(
      edge.from_location_id,
      edge.to_location_id,
      Boolean(edge.is_blocked),
      edgeBlockOverrides
    );
    if (eff === Boolean(edge.is_blocked)) {
      return edge;
    }
    return { ...edge, is_blocked: eff };
  });
}

export function resolveUnitTraversableEdges(params: {
  edges: readonly LocationEdge[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitItems?: readonly AccessCapableItem[];
  unitBypassLinks?: readonly MovementLinkOverride[];
}): LocationEdge[] {
  const effective = applyEdgeBlockOverrides(params.edges, params.edgeBlockOverrides);
  const itemOverrides = collectItemUnlockOverrides(params.unitItems);
  const combinedBypass = [...itemOverrides, ...(params.unitBypassLinks ?? [])];
  if (combinedBypass.length === 0) {
    return effective;
  }
  return effective.map((edge) => {
    if (!edge.is_blocked) return edge;
    if (overrideMatchesEdge(edge.from_location_id, edge.to_location_id, combinedBypass)) {
      return { ...edge, is_blocked: false };
    }
    return edge;
  });
}

export interface CampaignSpatialAccessContext {
  edgeBlockOverrides: Readonly<Record<string, boolean>>;
  playerBypassBlockedLinks: MovementLinkOverride[];
  playerItems: AccessCapableItem[];
  activePartyEscortItems: AccessCapableItem[];
  activePartyEscortBypassLinks: MovementLinkOverride[];
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
}

export function extractActivePlayerPartyAccessContext(params: {
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  parties?: readonly PartyRecord[] | null;
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>> | null;
  personaTurnState?: PersonaTurnStateSnapshot | null;
  personaSnapshot?: PersonaRecord | null;
  activeLocationId?: string | null;
  campaign?: Pick<CampaignRecord, "active_pov_actor_id" | "persona_character_id"> | null;
  activePovActorId?: string | null;
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
}): CampaignSpatialAccessContext {
  const {
    edgeBlockOverrides,
    parties = [],
    characterStates = {},
    personaTurnState,
    personaSnapshot,
    activeLocationId = null,
    campaign,
    activePovActorId,
    onUpdateEdgeBranchLock,
  } = params;

  const effPovId = activePovActorId ?? resolveActivePovActorId(campaign);
  const povContext: PovActorContext = campaign ?? effPovId;
  const activePovState = effPovId ? characterStates?.[effPovId] : undefined;

  const playerItems: AccessCapableItem[] = activePovState
    ? [
        ...(activePovState.equipped ?? personaTurnState?.equipped ?? personaSnapshot?.equipped ?? []),
        ...(activePovState.inventory ?? personaTurnState?.inventory ?? personaSnapshot?.inventory ?? []),
      ]
    : [
        ...(personaTurnState?.equipped ?? personaSnapshot?.equipped ?? []),
        ...(personaTurnState?.inventory ?? personaSnapshot?.inventory ?? []),
      ];
  const playerBypassBlockedLinks = resolveActorBypassBlockedLinks({
    characterStates,
    activePovActorId: effPovId,
    personaTurnState,
  });

  const activePlayerParty = (parties ?? []).find((p) =>
    isControlledParty(p, povContext)
  );
  const activePartyEscortItems: AccessCapableItem[] = [];
  const activePartyEscortBypassLinks: MovementLinkOverride[] = [];
  if (activePlayerParty && characterStates) {
    for (const memberId of activePlayerParty.member_ids) {
      if (isControlledActorId(memberId, povContext)) continue;
      const st = characterStates[memberId];
      if (!st) continue;
      if (st.movement_plan?.in_transit) continue;
      if (activeLocationId && st.current_location_id !== activeLocationId) continue;
      activePartyEscortItems.push(...(st.equipped ?? []), ...(st.inventory ?? []));
      if (st.movement_plan?.bypass_blocked_links) {
        activePartyEscortBypassLinks.push(...st.movement_plan.bypass_blocked_links);
      }
    }
  }

  return {
    edgeBlockOverrides: edgeBlockOverrides ?? {},
    playerBypassBlockedLinks,
    playerItems,
    activePartyEscortItems,
    activePartyEscortBypassLinks,
    onUpdateEdgeBranchLock,
  };
}
