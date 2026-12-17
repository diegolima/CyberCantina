import type {
  CampaignStateBundle,
  FastTravelReachabilityMap,
  LocationEdge,
  LocationNode,
  NeighborLocationView,
  WorldRecord,
} from "../types";
import { resolveBundleDiscoveredState } from "./actorIdentity";
import { isExitFastTravelCueEligible } from "./fastTravelHelpers";
import {
  compareHeapItems,
  computeEdgeRoutingWeight,
  resolveCampaignFastTravelTopology,
  type HeapItem,
} from "./fastTravelRouting";
import {
  buildRevealedEdgeSetAndPairs,
  isMovementEdgeRevealed,
} from "./movementHelpers";
import {
  extractActivePlayerPartyAccessContext,
  resolvePlayerMapEdgeAccess,
  type EdgeAccessResolution,
} from "./spatialAccessHelpers";
import { deriveTravelMinutes } from "./spatialDistance";

export type MapMoveActionKind =
  | "adjacent"
  | "distant_fast_travel"
  | "distant_step"
  | "disabled";

export type MapMoveIconKind =
  | "zap"
  | "move"
  | "route"
  | "lock"
  | "secret"
  | "unavailable";

export interface ResolvedMapMoveAction {
  kind: MapMoveActionKind;
  canExecute: boolean;
  label: string;
  compactLabel: string;
  etaLabel?: string | null;
  tooltip: string;
  icon: MapMoveIconKind;
  isBlockedCue?: boolean;
  isUndiscoveredSecret?: boolean;
  neighbor?: NeighborLocationView;
  towardDestinationName?: string | null;
  canFastMove?: boolean;
  fastTravelTargetId?: string;
  fastTravelDestinationName?: string;
}

export interface MapMoveController {
  resolveAction: (targetLocationId: string) => ResolvedMapMoveAction | null;
  executeMove: (
    targetLocationId: string,
    opts?: { fromFullMap?: boolean }
  ) => void;
  isMoveBusy: boolean;
}

export type RelaxedRouteResult =
  | {
      found: true;
      firstHopEdgeId: string;
      firstHopLocationId: string;
      hops: number;
      travelMinutes: number;
    }
  | {
      found: false;
      reason: "blocked" | "secret" | "unreachable";
    };

function isReachableByBfs(
  originId: string,
  targetId: string,
  adjacency: ReadonlyMap<string, readonly LocationEdge[]>
): boolean {
  if (originId === targetId) return true;
  const seen = new Set<string>([originId]);
  const queue: string[] = [originId];
  let head = 0;
  while (head < queue.length) {
    const u = queue[head++];
    for (const edge of adjacency.get(u) ?? []) {
      const v = edge.to_location_id;
      if (v === targetId) return true;
      if (!seen.has(v)) {
        seen.add(v);
        queue.push(v);
      }
    }
  }
  return false;
}

function isNeighborRevealed(
  nb: NeighborLocationView,
  activeLocId: string,
  edgesById: ReadonlyMap<string, LocationEdge>,
  revealedIds: Set<string>,
  revealedPairs: Set<string>
): boolean {
  const edge = edgesById.get(nb.edge_id);
  if (edge) {
    return isMovementEdgeRevealed(edge, revealedIds, revealedPairs);
  }
  return isMovementEdgeRevealed(
    {
      id: nb.edge_id,
      from_location_id: activeLocId,
      to_location_id: nb.destination.id,
      is_secret: Boolean(nb.is_secret),
    } as LocationEdge,
    revealedIds,
    revealedPairs
  );
}

/**
 * Compute the best 1st-hop route toward any visible destination by relaxing ONLY
 * `visited` and hop-limit constraints while preserving revealed-edge and access rules.
 */
export function computeRelaxedRouteFirstHop(params: {
  bundle: CampaignStateBundle | null | undefined;
  world: WorldRecord | null | undefined;
  targetLocationId: string;
  coLocatedPartyNpcIds: readonly string[];
}): RelaxedRouteResult {
  const { bundle, world, targetLocationId, coLocatedPartyNpcIds } = params;
  const originId = bundle?.active_location?.id;
  if (!bundle || !originId || !targetLocationId || originId === targetLocationId) {
    return { found: false, reason: "unreachable" };
  }

  const { locations, edges } = resolveCampaignFastTravelTopology(bundle, world);
  const locById = new Map<string, LocationNode>(
    locations.map((loc) => [loc.id, loc])
  );
  if (!locById.has(originId) || !locById.has(targetLocationId)) {
    return { found: false, reason: "unreachable" };
  }

  const unlockLore = Boolean(bundle.campaign?.world_settings?.unlock_lore);
  const discovered = resolveBundleDiscoveredState(bundle);
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    edges,
    discovered.revealed_edge_ids
  );

  const accessCtx = extractActivePlayerPartyAccessContext({
    edgeBlockOverrides: bundle.current_world_snapshot?.edge_block_overrides,
    parties: bundle.current_world_snapshot?.parties,
    characterStates: bundle.character_states,
    personaTurnState: bundle.current_persona_turn_state,
    personaSnapshot: bundle.campaign?.persona_snapshot,
    activeLocationId: originId,
    campaign: bundle.campaign,
  });

  // Include active-location co-located party NPCs passed explicitly when snapshot parties omit them
  const escortItems = [...accessCtx.activePartyEscortItems];
  const escortBypass = [...accessCtx.activePartyEscortBypassLinks];
  for (const cid of coLocatedPartyNpcIds) {
    const st = bundle.character_states?.[cid];
    if (!st) continue;
    escortItems.push(...(st.equipped ?? []), ...(st.inventory ?? []));
    if (st.movement_plan?.bypass_blocked_links) {
      escortBypass.push(...st.movement_plan.bypass_blocked_links);
    }
  }

  const relaxedAdj = new Map<string, LocationEdge[]>();
  const revealedAllAdj = new Map<string, LocationEdge[]>();
  const allEdgesAdj = new Map<string, LocationEdge[]>();

  for (const edge of edges) {
    const u = edge.from_location_id;
    const v = edge.to_location_id;
    if (!locById.has(u) || !locById.has(v)) continue;

    if (unlockLore) {
      const anyList = allEdgesAdj.get(u) ?? [];
      anyList.push(edge);
      allEdgesAdj.set(u, anyList);
    }

    if (!isMovementEdgeRevealed(edge, revealedIds, revealedPairs)) continue;

    const revList = revealedAllAdj.get(u) ?? [];
    revList.push(edge);
    revealedAllAdj.set(u, revList);

    const access = resolvePlayerMapEdgeAccess({
      fromLocationId: u,
      toLocationId: v,
      baseIsBlocked: Boolean(edge.is_blocked),
      edgeBlockOverrides: accessCtx.edgeBlockOverrides,
      playerItems: accessCtx.playerItems,
      playerBypassLinks: accessCtx.playerBypassBlockedLinks,
      activePartyEscortItems: escortItems,
      activePartyEscortBypassLinks: escortBypass,
    });
    if (!access.traversable || access.status === "blocked") continue;

    const list = relaxedAdj.get(u) ?? [];
    list.push(edge);
    relaxedAdj.set(u, list);
  }

  for (const list of relaxedAdj.values()) {
    list.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  }

  const heap: HeapItem[] = [
    {
      weight: 0,
      hops: 0,
      edgeIds: [],
      locationIds: [originId],
      edges: [],
      nodeId: originId,
    },
  ];
  const settled = new Set<string>();

  while (heap.length > 0) {
    heap.sort(compareHeapItems);
    const curr = heap.shift()!;
    if (settled.has(curr.nodeId)) continue;
    settled.add(curr.nodeId);

    if (curr.nodeId === targetLocationId && curr.hops > 0) {
      const travelMinutes = curr.edges.reduce(
        (acc, e) => acc + deriveTravelMinutes(e.distance_meters, e.speed_modifier),
        0
      );
      return {
        found: true,
        firstHopEdgeId: curr.edgeIds[0],
        firstHopLocationId: curr.locationIds[1],
        hops: curr.hops,
        travelMinutes,
      };
    }

    for (const edge of relaxedAdj.get(curr.nodeId) ?? []) {
      const v = edge.to_location_id;
      if (settled.has(v)) continue;
      heap.push({
        weight: curr.weight + computeEdgeRoutingWeight(edge),
        hops: curr.hops + 1,
        edgeIds: [...curr.edgeIds, edge.id],
        locationIds: [...curr.locationIds, v],
        edges: [...curr.edges, edge],
        nodeId: v,
      });
    }
  }

  if (isReachableByBfs(originId, targetLocationId, revealedAllAdj)) {
    return { found: false, reason: "blocked" };
  }
  if (unlockLore && isReachableByBfs(originId, targetLocationId, allEdgesAdj)) {
    return { found: false, reason: "secret" };
  }
  return { found: false, reason: "unreachable" };
}

/**
 * Resolve the primary in-character map movement action for any non-current location
 * across Minimap previews, Minimap cluster rows, and Full Map surfaces.
 */
export function resolveMapMoveAction(params: {
  bundle: CampaignStateBundle | null | undefined;
  world: WorldRecord | null | undefined;
  targetLocationId: string;
  coLocatedPartyNpcIds: readonly string[];
  fastMoveEnabled: boolean;
  isEditingTurn: boolean;
  travelUnavailableReason: string | null;
  reachability: FastTravelReachabilityMap | null | undefined;
}): ResolvedMapMoveAction | null {
  const {
    bundle,
    world,
    targetLocationId,
    coLocatedPartyNpcIds,
    fastMoveEnabled,
    isEditingTurn,
    travelUnavailableReason,
    reachability,
  } = params;

  const activeLocId = bundle?.active_location?.id;
  if (!bundle || !activeLocId || !targetLocationId || targetLocationId === activeLocId) {
    return null;
  }

  const unlockLore = Boolean(bundle.campaign?.world_settings?.unlock_lore);
  const { locations, edges } = resolveCampaignFastTravelTopology(bundle, world);
  const edgesById = new Map<string, LocationEdge>(edges.map((e) => [e.id, e]));
  const discovered = resolveBundleDiscoveredState(bundle);
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    edges,
    discovered.revealed_edge_ids
  );

  const accessCtx = extractActivePlayerPartyAccessContext({
    edgeBlockOverrides: bundle.current_world_snapshot?.edge_block_overrides,
    parties: bundle.current_world_snapshot?.parties,
    characterStates: bundle.character_states,
    personaTurnState: bundle.current_persona_turn_state,
    personaSnapshot: bundle.campaign?.persona_snapshot,
    activeLocationId: activeLocId,
    campaign: bundle.campaign,
  });
  const escortItems = [...accessCtx.activePartyEscortItems];
  const escortBypass = [...accessCtx.activePartyEscortBypassLinks];
  for (const cid of coLocatedPartyNpcIds) {
    const st = bundle.character_states?.[cid];
    if (!st) continue;
    escortItems.push(...(st.equipped ?? []), ...(st.inventory ?? []));
    if (st.movement_plan?.bypass_blocked_links) {
      escortBypass.push(...st.movement_plan.bypass_blocked_links);
    }
  }

  // Step A: Inspect ALL 1-hop neighbor entries to targetLocationId (avoids GM Mode secret shadowing)
  const matchingNeighbors = (bundle.neighbor_locations ?? []).filter(
    (nb) => nb.destination.id === targetLocationId
  );
  const revealedNeighbors: Array<{
    nb: NeighborLocationView;
    access: EdgeAccessResolution;
    minutes: number;
  }> = [];
  const unrevealedSecretNeighbors: NeighborLocationView[] = [];

  for (const nb of matchingNeighbors) {
    if (isNeighborRevealed(nb, activeLocId, edgesById, revealedIds, revealedPairs)) {
      const access = resolvePlayerMapEdgeAccess({
        fromLocationId: activeLocId,
        toLocationId: nb.destination.id,
        baseIsBlocked: Boolean(nb.is_blocked),
        edgeBlockOverrides: accessCtx.edgeBlockOverrides,
        playerItems: accessCtx.playerItems,
        playerBypassLinks: accessCtx.playerBypassBlockedLinks,
        activePartyEscortItems: escortItems,
        activePartyEscortBypassLinks: escortBypass,
      });
      revealedNeighbors.push({
        nb,
        access,
        minutes: deriveTravelMinutes(nb.distance_meters, nb.speed_modifier),
      });
    } else {
      unrevealedSecretNeighbors.push(nb);
    }
  }

  if (revealedNeighbors.length > 0) {
    revealedNeighbors.sort((a, b) => {
      const aOpen = a.access.traversable && a.access.status !== "blocked" ? 0 : 1;
      const bOpen = b.access.traversable && b.access.status !== "blocked" ? 0 : 1;
      if (aOpen !== bOpen) return aOpen - bOpen;
      if (a.minutes !== b.minutes) return a.minutes - b.minutes;
      return a.nb.edge_id.localeCompare(b.nb.edge_id);
    });

    const best = revealedNeighbors[0];
    const isBlockedCue = best.access.status === "blocked";
    const canFastMove =
      !isEditingTurn &&
      isExitFastTravelCueEligible({
        nb: best.nb,
        bundle,
        coLocatedPartyNpcIds,
        fastMoveEnabled,
        hasClientBypass: false,
      });

    if (isEditingTurn) {
      return {
        kind: "adjacent",
        canExecute: false,
        label: "Go Here",
        compactLabel: "Go",
        icon: isBlockedCue ? "lock" : "move",
        isBlockedCue,
        canFastMove: false,
        neighbor: best.nb,
        tooltip: "Unavailable while editing",
      };
    }

    return {
      kind: "adjacent",
      canExecute: true,
      label: "Go Here",
      compactLabel: "Go",
      icon: canFastMove ? "zap" : isBlockedCue ? "lock" : "move",
      isBlockedCue,
      canFastMove,
      neighbor: best.nb,
      tooltip: canFastMove
        ? `Fast move to ${best.nb.destination.name} via ${best.nb.direction_label}`
        : isBlockedCue
          ? `Attempt blocked exit to ${best.nb.destination.name} via ${best.nb.direction_label}`
          : `Go to ${best.nb.destination.name} via ${best.nb.direction_label}`,
    };
  }

  // Step B: Distant location (or 1-hop secret-only neighbor checking for a longer revealed route)
  const route = reachability?.routesByLocationId.get(targetLocationId);
  if (route) {
    if (isEditingTurn) {
      return {
        kind: "distant_fast_travel",
        canExecute: false,
        label: "Travel Here",
        compactLabel: "Travel",
        etaLabel: route.etaLabel,
        icon: "zap",
        fastTravelTargetId: targetLocationId,
        fastTravelDestinationName: route.locationName,
        tooltip: "Unavailable while editing",
      };
    }
    if (!travelUnavailableReason) {
      return {
        kind: "distant_fast_travel",
        canExecute: true,
        label: "Travel Here",
        compactLabel: "Travel",
        etaLabel: route.etaLabel,
        icon: "zap",
        fastTravelTargetId: targetLocationId,
        fastTravelDestinationName: route.locationName,
        tooltip: `Fast travel to ${route.locationName} (${route.etaLabel})`,
      };
    }
  }

  const fallback = computeRelaxedRouteFirstHop({
    bundle,
    world,
    targetLocationId,
    coLocatedPartyNpcIds,
  });

  if (fallback.found) {
    const firstHopNb =
      (bundle.neighbor_locations ?? []).find(
        (nb) =>
          nb.edge_id === fallback.firstHopEdgeId &&
          isNeighborRevealed(nb, activeLocId, edgesById, revealedIds, revealedPairs)
      ) ??
      (bundle.neighbor_locations ?? []).find(
        (nb) =>
          nb.destination.id === fallback.firstHopLocationId &&
          isNeighborRevealed(nb, activeLocId, edgesById, revealedIds, revealedPairs)
      );

    if (firstHopNb) {
      const targetName =
        locations.find((l) => l.id === targetLocationId)?.name ??
        world?.locations.find((l) => l.id === targetLocationId)?.name ??
        "destination";
      const canFastMoveFirstHop =
        !isEditingTurn &&
        isExitFastTravelCueEligible({
          nb: firstHopNb,
          bundle,
          coLocatedPartyNpcIds,
          fastMoveEnabled,
          hasClientBypass: false,
        });
      const fallbackReason = isEditingTurn
        ? "Unavailable while editing"
        : (travelUnavailableReason ??
          reachability?.disabledReasonByLocationId.get(targetLocationId) ??
          "Route passes unvisited locations");

      return {
        kind: "distant_step",
        canExecute: !isEditingTurn,
        label: `Head Toward (via ${firstHopNb.destination.name})`,
        compactLabel: `Via ${firstHopNb.destination.name}`,
        icon: "route",
        neighbor: firstHopNb,
        towardDestinationName: targetName,
        canFastMove: canFastMoveFirstHop,
        tooltip: isEditingTurn
          ? "Unavailable while editing"
          : `${fallbackReason} — takes 1st step via ${firstHopNb.destination.name}`,
      };
    }
  }

  const isSecretOnly =
    unrevealedSecretNeighbors.length > 0 ||
    (!fallback.found && fallback.reason === "secret");
  if (isSecretOnly && unlockLore) {
    return {
      kind: "disabled",
      canExecute: false,
      isUndiscoveredSecret: true,
      label: "Secret Passage",
      compactLabel: "Unavailable",
      icon: "secret",
      tooltip: "Undiscovered secret passage",
    };
  }

  if (!fallback.found && fallback.reason === "blocked") {
    return {
      kind: "disabled",
      canExecute: false,
      label: "Unavailable",
      compactLabel: "Unavailable",
      icon: "lock",
      tooltip: "Blocked passage",
    };
  }

  return {
    kind: "disabled",
    canExecute: false,
    label: "Unavailable",
    compactLabel: "Unavailable",
    icon: "unavailable",
    tooltip: "No known route",
  };
}
