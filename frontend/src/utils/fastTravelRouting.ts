import type {
  AppointmentEntry,
  CampaignStateBundle,
  FastTravelReachabilityMap,
  FastTravelRouteSummary,
  LocationContainer,
  LocationEdge,
  LocationNode,
  WorldRecord,
} from "../types";
import {
  isAppointmentAttendeeControlled,
  isControlledParty,
  resolveActivePovActorId,
  resolveActorBypassBlockedLinks,
  resolveBundleDiscoveredState,
} from "./actorIdentity";
import { isOriginClearForFastTravelCue } from "./fastTravelHelpers";
import {
  buildRevealedEdgeSetAndPairs,
  formatUtcTimestamp,
  isMovementEdgeRevealed,
  parseWorldTimestamp,
} from "./movementHelpers";
import {
  resolvePlayerMapEdgeAccess,
  type AccessCapableItem,
} from "./spatialAccessHelpers";
import {
  clampEdgeDistanceMeters,
  clampEdgeSpeedModifier,
  deriveTravelMinutes,
  MAX_EDGE_OBSTACLES,
  WALKING_METERS_PER_MINUTE,
} from "./spatialDistance";
import { formatTravelMinutesCompact } from "./scheduleHelpers";

export const MAX_FAST_TRAVEL_HOPS = 32;

const MIN_EFFECTIVE_LEG_MINUTES = 0.01;

const EMPTY_REACHABILITY: FastTravelReachabilityMap = {
  originLocationId: null,
  routesByLocationId: new Map(),
  destinations: [],
  disabledLocationIds: new Set(),
  disabledReasonByLocationId: new Map(),
  dimmedContainerIds: new Set(),
};

export function computeEdgeRoutingWeight(edge: LocationEdge): number {
  const dist = clampEdgeDistanceMeters(edge.distance_meters);
  const speed = clampEdgeSpeedModifier(edge.speed_modifier ?? 1.0);
  const dur = Math.max(
    MIN_EFFECTIVE_LEG_MINUTES,
    dist / (WALKING_METERS_PER_MINUTE * speed)
  );
  const obsCount = Math.min(edge.obstacles?.length ?? 0, MAX_EDGE_OBSTACLES);
  return dur * (1.0 + 0.15 * obsCount);
}

export function compareStringTuples(a: readonly string[], b: readonly string[]): number {
  const minLen = Math.min(a.length, b.length);
  for (let i = 0; i < minLen; i++) {
    if (a[i] < b[i]) return -1;
    if (a[i] > b[i]) return 1;
  }
  return a.length - b.length;
}

function formatContainerBreadcrumb(
  containerId: string | null | undefined,
  containersById: ReadonlyMap<string, LocationContainer>
): string {
  if (!containerId) return "";
  const names: string[] = [];
  const seen = new Set<string>();
  let curr: string | null | undefined = containerId;
  while (curr && containersById.has(curr) && !seen.has(curr)) {
    seen.add(curr);
    const cont: LocationContainer = containersById.get(curr)!;
    names.push(cont.name);
    curr = cont.parent_container_id ?? null;
  }
  return names.reverse().join(" › ");
}

function isReachableByBfs(
  originId: string,
  adjacency: ReadonlyMap<string, readonly LocationEdge[]>
): Set<string> {
  const seen = new Set<string>([originId]);
  const queue: string[] = [originId];
  let head = 0;
  while (head < queue.length) {
    const u = queue[head++];
    for (const edge of adjacency.get(u) ?? []) {
      const v = edge.to_location_id;
      if (!seen.has(v)) {
        seen.add(v);
        queue.push(v);
      }
    }
  }
  return seen;
}

export interface HeapItem {
  weight: number;
  hops: number;
  edgeIds: string[];
  locationIds: string[];
  edges: LocationEdge[];
  nodeId: string;
}

export function compareHeapItems(a: HeapItem, b: HeapItem): number {
  const diff = Math.round(a.weight * 1e9) - Math.round(b.weight * 1e9);
  if (diff !== 0) return diff;
  if (a.hops !== b.hops) return a.hops - b.hops;
  return compareStringTuples(a.edgeIds, b.edgeIds);
}

/**
 * Resolve branch-scoped campaign map topology for fast travel, falling back to
 * base world fields only when branch-scoped arrays are absent (e.g., partial test fixtures).
 */
export function resolveCampaignFastTravelTopology(
  bundle: CampaignStateBundle | null | undefined,
  world: WorldRecord | null | undefined
): {
  locations: LocationNode[];
  containers: LocationContainer[];
  edges: LocationEdge[];
} {
  const locations =
    bundle?.visible_locations && bundle.visible_locations.length > 0
      ? bundle.visible_locations
      : (world?.locations ?? []);
  const containers =
    bundle?.containers !== undefined
      ? bundle.containers
      : (world?.containers ?? []);
  const edges =
    bundle?.visible_edges !== undefined
      ? bundle.visible_edges
      : (world?.edges ?? []);
  return { locations, containers, edges };
}

/**
 * Compute static fast-travel reachability, shortest-time paths, disabled tooltips,
 * and container dimming with exact backend routing parity and zero anti-radar leaks.
 */
export function computeFastTravelReachabilityMap(params: {
  bundle: CampaignStateBundle | null | undefined;
  world: WorldRecord | null | undefined;
  coLocatedPartyNpcIds: readonly string[];
}): FastTravelReachabilityMap {
  const { bundle, world, coLocatedPartyNpcIds } = params;
  if (!bundle || !world || !bundle.active_location?.id) {
    return EMPTY_REACHABILITY;
  }

  const { locations, containers, edges } = resolveCampaignFastTravelTopology(
    bundle,
    world
  );
  const originId = bundle.active_location.id;
  const locById = new Map<string, LocationNode>(
    locations.map((loc) => [loc.id, loc])
  );
  if (!locById.has(originId)) {
    return EMPTY_REACHABILITY;
  }

  const containersById = new Map<string, LocationContainer>(
    containers.map((c) => [c.id, c])
  );
  const snapshot = bundle.current_world_snapshot;
  const discovered = resolveBundleDiscoveredState(bundle);
  const visitedIds = new Set(discovered.visited_location_ids);
  if (visitedIds.size === 0) {
    visitedIds.add(originId);
  }
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    edges,
    discovered.revealed_edge_ids
  );

  const playerState = bundle.current_persona_turn_state;
  const persona = bundle.campaign?.persona_snapshot;
  const effPovId = resolveActivePovActorId(bundle.campaign);
  const povState = effPovId ? bundle.character_states?.[effPovId] : undefined;
  const playerItems: AccessCapableItem[] = [
    ...(povState?.equipped ?? playerState?.equipped ?? persona?.equipped ?? []),
    ...(povState?.inventory ?? playerState?.inventory ?? persona?.inventory ?? []),
  ];
  const playerBypass = resolveActorBypassBlockedLinks({
    characterStates: bundle.character_states,
    activePovActorId: effPovId,
    personaTurnState: playerState,
  });
  const escortItems: AccessCapableItem[] = [];
  const escortBypass = [];
  for (const cid of coLocatedPartyNpcIds) {
    const st = bundle.character_states?.[cid];
    if (!st) continue;
    escortItems.push(...(st.equipped ?? []), ...(st.inventory ?? []));
    if (st.movement_plan?.bypass_blocked_links) {
      escortBypass.push(...st.movement_plan.bypass_blocked_links);
    }
  }

  const fastAdj = new Map<string, LocationEdge[]>();
  const revealedVisitedAdj = new Map<string, LocationEdge[]>();

  for (const edge of edges) {
    const u = edge.from_location_id;
    const v = edge.to_location_id;
    if (!locById.has(u) || !locById.has(v)) continue;
    if (!visitedIds.has(u) || !visitedIds.has(v)) continue;
    if (!isMovementEdgeRevealed(edge, revealedIds, revealedPairs)) continue;

    const revList = revealedVisitedAdj.get(u) ?? [];
    revList.push(edge);
    revealedVisitedAdj.set(u, revList);

    const access = resolvePlayerMapEdgeAccess({
      fromLocationId: u,
      toLocationId: v,
      baseIsBlocked: Boolean(edge.is_blocked),
      edgeBlockOverrides: snapshot?.edge_block_overrides,
      playerItems,
      playerBypassLinks: playerBypass,
      activePartyEscortItems: escortItems,
      activePartyEscortBypassLinks: escortBypass,
    });
    if (!access.traversable || access.status === "blocked") continue;

    const list = fastAdj.get(u) ?? [];
    list.push(edge);
    fastAdj.set(u, list);
  }
  for (const list of fastAdj.values()) {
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
  const minHopsSeen = new Map<string, number>();
  const routesByLocationId = new Map<string, FastTravelRouteSummary>();

  while (heap.length > 0) {
    heap.sort(compareHeapItems);
    const curr = heap.shift()!;
    const prevMinHops = minHopsSeen.get(curr.nodeId) ?? MAX_FAST_TRAVEL_HOPS + 1;
    if (curr.hops >= prevMinHops) continue;
    minHopsSeen.set(curr.nodeId, curr.hops);

    if (curr.hops > 0 && !routesByLocationId.has(curr.nodeId)) {
      const loc = locById.get(curr.nodeId)!;
      const travelMinutes = curr.edges.reduce(
        (acc, e) => acc + deriveTravelMinutes(e.distance_meters, e.speed_modifier),
        0
      );
      routesByLocationId.set(curr.nodeId, {
        locationId: loc.id,
        locationName: loc.name,
        containerBreadcrumb: formatContainerBreadcrumb(loc.container_id, containersById),
        pathLocationIds: curr.locationIds,
        pathEdgeIds: curr.edgeIds,
        travelMinutes,
        weightMinutes: curr.weight,
        hops: curr.hops,
        etaLabel: `~${formatTravelMinutesCompact(travelMinutes)} · ${curr.hops} ${curr.hops === 1 ? "hop" : "hops"}`,
      });
    }

    if (curr.hops >= MAX_FAST_TRAVEL_HOPS) continue;
    for (const edge of fastAdj.get(curr.nodeId) ?? []) {
      const v = edge.to_location_id;
      const nextHops = curr.hops + 1;
      if (nextHops >= (minHopsSeen.get(v) ?? MAX_FAST_TRAVEL_HOPS + 1)) continue;
      heap.push({
        weight: curr.weight + computeEdgeRoutingWeight(edge),
        hops: nextHops,
        edgeIds: [...curr.edgeIds, edge.id],
        locationIds: [...curr.locationIds, v],
        edges: [...curr.edges, edge],
        nodeId: v,
      });
    }
  }

  const unboundedReachable = isReachableByBfs(originId, fastAdj);
  const visitedRevealedReachable = isReachableByBfs(originId, revealedVisitedAdj);

  const disabledLocationIds = new Set<string>();
  const disabledReasonByLocationId = new Map<string, string>();
  const validContainerIds = new Set<string>();

  for (const loc of locations) {
    if (loc.id === originId) {
      disabledLocationIds.add(loc.id);
      disabledReasonByLocationId.set(loc.id, "Current location");
      continue;
    }
    if (routesByLocationId.has(loc.id)) {
      let cid = loc.container_id ?? null;
      const seen = new Set<string>();
      while (cid && !seen.has(cid)) {
        seen.add(cid);
        validContainerIds.add(cid);
        cid = containersById.get(cid)?.parent_container_id ?? null;
      }
      continue;
    }
    disabledLocationIds.add(loc.id);
    if (!visitedIds.has(loc.id)) {
      disabledReasonByLocationId.set(loc.id, "Not yet visited");
    } else if (unboundedReachable.has(loc.id)) {
      disabledReasonByLocationId.set(
        loc.id,
        `Exceeds ${MAX_FAST_TRAVEL_HOPS}-hop limit`
      );
    } else if (!visitedRevealedReachable.has(loc.id)) {
      disabledReasonByLocationId.set(loc.id, "No fast-travel route");
    } else {
      disabledReasonByLocationId.set(loc.id, "Blocked passage");
    }
  }

  const dimmedContainerIds = new Set<string>();
  for (const cont of containers) {
    if (!validContainerIds.has(cont.id)) {
      dimmedContainerIds.add(cont.id);
    }
  }

  const destinations = Array.from(routesByLocationId.values()).sort((a, b) => {
    if (a.travelMinutes !== b.travelMinutes) return a.travelMinutes - b.travelMinutes;
    if (a.hops !== b.hops) return a.hops - b.hops;
    return a.locationName.localeCompare(b.locationName);
  });

  return {
    originLocationId: originId,
    routesByLocationId,
    destinations,
    disabledLocationIds,
    disabledReasonByLocationId,
    dimmedContainerIds,
  };
}

/**
 * Determine whether fast-travel can start from the current room, editing state, and map load state.
 */
export function resolveOriginFastTravelBlockReason(params: {
  bundle: CampaignStateBundle | null | undefined;
  world: WorldRecord | null | undefined;
  coLocatedPartyNpcIds: readonly string[];
  isEditingTurn: boolean;
}): string | null {
  const { bundle, world, coLocatedPartyNpcIds, isEditingTurn } = params;
  if (isEditingTurn) return "Unavailable while editing";
  if (!bundle) return "Campaign state unavailable";
  if (!world) return "Map data loading";
  if (isOriginClearForFastTravelCue(bundle, coLocatedPartyNpcIds)) {
    return null;
  }

  const companionSet = new Set(coLocatedPartyNpcIds);
  const parties = bundle.current_world_snapshot?.parties ?? [];
  const hasPartyAppt = parties.some(
    (p) =>
      isControlledParty(p, bundle.campaign) &&
      p.movement_plan?.appointments?.some(
        (a) => a.status === "ongoing" || a.status === "ongoing_partial"
      )
  );
  const hasCharAppt = (bundle.present_character_ids ?? []).some((cid) =>
    bundle.character_states?.[cid]?.movement_plan?.appointments?.some(
      (a) => a.status === "ongoing" || a.status === "ongoing_partial"
    )
  );
  if (hasPartyAppt || hasCharAppt) {
    return "Cannot fast travel while an appointment is ongoing";
  }
  const hasActiveUnit =
    (bundle.present_character_ids ?? []).some((cid) => !companionSet.has(cid)) ||
    parties.some(
      (p) =>
        !isControlledParty(p, bundle.campaign) &&
        p.location_id === bundle.active_location.id &&
        !p.movement_plan?.in_transit
    );
  return hasActiveUnit
    ? "Cannot fast travel while characters are active here"
    : "Cannot fast travel from this location";
}

export function filterTravelDestinations(
  destinations: readonly FastTravelRouteSummary[],
  query: string
): FastTravelRouteSummary[] {
  const q = query.trim().toLowerCase();
  if (!q) return [...destinations];

  const scored: Array<{ tier: number; dest: FastTravelRouteSummary }> = [];
  for (const dest of destinations) {
    const nameLow = dest.locationName.toLowerCase();
    const crumbLow = dest.containerBreadcrumb.toLowerCase();
    let tier: number | null = null;
    if (nameLow === q) tier = 0;
    else if (nameLow.startsWith(q)) tier = 1;
    else if (nameLow.includes(q)) tier = 2;
    else if (crumbLow.includes(q)) tier = 3;
    if (tier !== null) {
      scored.push({ tier, dest });
    }
  }
  scored.sort((a, b) => {
    if (a.tier !== b.tier) return a.tier - b.tier;
    if (a.dest.travelMinutes !== b.dest.travelMinutes) {
      return a.dest.travelMinutes - b.dest.travelMinutes;
    }
    if (a.dest.hops !== b.dest.hops) return a.dest.hops - b.dest.hops;
    return a.dest.locationName.localeCompare(b.dest.locationName);
  });
  return scored.map((item) => item.dest);
}

export type ResolveTravelTargetResult =
  | { kind: "resolved"; dest: FastTravelRouteSummary }
  | { kind: "empty" }
  | { kind: "ambiguous"; matches: FastTravelRouteSummary[] }
  | { kind: "none"; query: string };

export function resolveTravelTargetFromQuery(
  query: string,
  destinations: readonly FastTravelRouteSummary[]
): ResolveTravelTargetResult {
  const trimmed = query.trim();
  if (!trimmed) return { kind: "empty" };
  const qLow = trimmed.toLowerCase();
  const exact = destinations.filter(
    (d) => d.locationName.trim().toLowerCase() === qLow
  );
  if (exact.length === 1) {
    return { kind: "resolved", dest: exact[0] };
  }
  if (exact.length > 1) {
    return { kind: "ambiguous", matches: exact };
  }
  return { kind: "none", query: trimmed };
}

/**
 * Warn softly if estimated travel arrival reaches a pending player-visible appointment.
 * Strictly ignores private NPC-only schedules so off-screen routines never leak.
 */
export function findUpcomingAppointmentConflict(params: {
  bundle: CampaignStateBundle | null | undefined;
  route: FastTravelRouteSummary | null | undefined;
  coLocatedPartyNpcIds: readonly string[];
}): string | null {
  const { bundle, route, coLocatedPartyNpcIds } = params;
  if (!bundle || !route) return null;
  const nowDt = parseWorldTimestamp(bundle.current_world_snapshot?.world_timestamp);
  if (!nowDt) return null;

  const arrivalMs = nowDt.getTime() + Math.max(1, route.travelMinutes) * 60_000;
  const parties = bundle.current_world_snapshot?.parties ?? [];
  const playerParty = parties.find((p) => isControlledParty(p, bundle.campaign));
  const playerPartyId = playerParty?.id ?? null;
  const companionSet = new Set(coLocatedPartyNpcIds);

  const candidates: AppointmentEntry[] = [];
  const collectVisible = (
    appts: readonly AppointmentEntry[] | undefined,
    isPlayerUnit: boolean
  ) => {
    for (const appt of appts ?? []) {
      if (appt.status && appt.status !== "pending") continue;
      const isVisible =
        isPlayerUnit ||
        Boolean(
          appt.meeting_with?.some(
            (m) =>
              isAppointmentAttendeeControlled(m, bundle.campaign) ||
              (playerPartyId !== null && m.kind === "party" && m.id === playerPartyId) ||
              (m.kind === "character" && companionSet.has(m.id))
          )
        );
      if (isVisible) candidates.push(appt);
    }
  };

  for (const party of parties) {
    collectVisible(
      party.movement_plan?.appointments,
      Boolean(playerPartyId && party.id === playerPartyId)
    );
  }
  for (const [cid, st] of Object.entries(bundle.character_states ?? {})) {
    collectVisible(st.movement_plan?.appointments, companionSet.has(cid));
  }

  let earliest: { appt: AppointmentEntry; ts: number } | null = null;
  for (const appt of candidates) {
    const dt = parseWorldTimestamp(appt.scheduled_arrival_at);
    if (!dt) continue;
    const ms = dt.getTime();
    if (ms >= nowDt.getTime() && ms <= arrivalMs) {
      if (!earliest || ms < earliest.ts) {
        earliest = { appt, ts: ms };
      }
    }
  }

  if (!earliest) return null;
  const arrivalStr = formatUtcTimestamp(new Date(arrivalMs));
  const label = earliest.appt.label?.trim() || "Scheduled appointment";
  return `Arrival (~${arrivalStr}) overlaps "${label}" at ${earliest.appt.scheduled_arrival_at}.`;
}

export function buildTravelDestinationChoices(
  destinations: readonly FastTravelRouteSummary[],
  query: string
) {
  return filterTravelDestinations(destinations, query).map((dest) => ({
    key: `loc:${dest.locationId}`,
    stage: "location" as const,
    commandId: "travel" as const,
    subcommandId: null,
    locationId: dest.locationId,
    breadcrumb: dest.containerBreadcrumb || null,
    etaLabel: dest.etaLabel,
    label: dest.locationName,
    syntax: dest.etaLabel,
    description: dest.containerBreadcrumb || "Top-level area",
    iconKey: "signpost" as const,
    accent: "cyan" as const,
    matchedAlias: null,
    available: true,
    unavailableReason: null,
  }));
}

export function validateTravelDestinationSelection(
  query: string,
  targetLocationId: string | null | undefined,
  destinations: readonly FastTravelRouteSummary[] | undefined
): string | null {
  if (targetLocationId) {
    if (destinations && !destinations.some((d) => d.locationId === targetLocationId)) {
      return "That destination is no longer reachable via fast travel.";
    }
    return null;
  }
  const resolved = resolveTravelTargetFromQuery(query, destinations ?? []);
  if (resolved.kind === "empty") return "Choose a reachable destination.";
  if (resolved.kind === "ambiguous") {
    return "Multiple locations share that name — pick one from the list.";
  }
  if (resolved.kind === "none") {
    return `No reachable fast-travel destination matches "${resolved.query}".`;
  }
  return null;
}
