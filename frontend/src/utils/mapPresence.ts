import {
  USER_PARTY_MEMBER_ID,
  type CampaignStateBundle,
  type CharacterMapFocusTarget,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type CompassDirection,
  type LocationEdge,
  type LocationNode,
  type PartyRecord,
} from "../types";
import {
  buildRevealedEdgeSetAndPairs,
  computeNonSecretReachableLocationIds,
  isCharacterInTransit,
  isMovementEdgeRevealed,
} from "./movementHelpers";

export interface MapOccupantItem {
  id: string;
  name: string;
  locationId: string;
  locationName?: string;
  partyId?: string | null;
  partyName?: string | null;
  inTransit: boolean;
  transitLabel?: string | null;
}

export interface MapTransitUnit {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  memberIds: string[];
  memberNames: string[];
  fromId: string;
  toId: string;
  edgeId?: string;
  pairKey: string;
  summaryLabel: string;
}

export interface MapTransitBucket {
  pairKey: string;
  nodeAId: string;
  nodeBId: string;
  units: MapTransitUnit[];
  occupantCount: number;
  isGroup: boolean;
  tooltip: string;
}

export interface VisibleMapPresenceModel {
  playerReachableIds: Set<string> | null;
  visibleEdges: LocationEdge[];
  hiddenCharacterIds: Set<string>;
  visibleStationaryLocationByCharId: Record<string, string>;
  stationaryByLocationId: Record<string, MapOccupantItem[]>;
  visibleTransitUnits: MapTransitUnit[];
  visibleTransitByCharId: Record<string, MapTransitUnit>;
  transitBucketsByPairKey: Record<string, MapTransitBucket>;
}

export interface ProjectedMapPresenceModel {
  locationOccupantsById: Record<string, MapOccupantItem[]>;
  ghostOccupantsById: Record<string, MapOccupantItem[]>;
  supernodeOccupantsById: Record<string, MapOccupantItem[]>;
  projectedTransitBucketsByPairKey: Record<string, MapTransitBucket>;
}

export type MinimapHoverHighlight =
  | { kind: "node"; locationId: string }
  | { kind: "transit-ray"; neighborId: string }
  | { kind: "route-to"; firstHopNeighborId: string; hopCount: number };

export interface CharacterMapVisibilityResult {
  isVisibleOnMap: boolean;
  isInTransit: boolean;
  safeElsewhereLocationName?: string;
  mapFocusTarget: CharacterMapFocusTarget | null;
}

export function canonicalLocationPairKey(a: string, b: string): string {
  return a <= b ? `${a}|${b}` : `${b}|${a}`;
}

function buildPartyLookup(parties: readonly PartyRecord[]): Map<string, PartyRecord> {
  const partyByMemberId = new Map<string, PartyRecord>();
  for (const p of parties) {
    for (const mid of p.member_ids) {
      if (mid === USER_PARTY_MEMBER_ID) continue;
      if (!partyByMemberId.has(mid)) {
        partyByMemberId.set(mid, p);
      }
    }
  }
  return partyByMemberId;
}

function findVisibleTransitEdge(
  fromId: string,
  toId: string,
  visibleEdges: readonly LocationEdge[],
  allEdges: readonly LocationEdge[],
  unlockLore: boolean
): LocationEdge | undefined {
  const exactVisible = visibleEdges.find(
    (e) => e.from_location_id === fromId && e.to_location_id === toId
  );
  if (exactVisible) return exactVisible;
  if (unlockLore) {
    return (
      allEdges.find(
        (e) => e.from_location_id === fromId && e.to_location_id === toId
      ) ??
      allEdges.find(
        (e) => e.from_location_id === toId && e.to_location_id === fromId
      )
    );
  }
  return undefined;
}

function formatTransitUnitSummary(
  unitLabel: string,
  memberNames: readonly string[],
  fromName: string,
  toName: string,
  unitKind: "party" | "solo"
): string {
  const leg = `${fromName} → ${toName}`;
  if (unitKind === "party" && memberNames.length > 0) {
    return `${unitLabel} (${memberNames.join(", ")}) · ${leg}`;
  }
  return `${unitLabel} · ${leg}`;
}

function buildTransitBucketTooltip(units: readonly MapTransitUnit[]): string {
  if (units.length === 1) {
    return `In transit: ${units[0].summaryLabel}`;
  }
  return `In transit (${units.length}): ${units.map((u) => u.summaryLabel).join("; ")}`;
}

function addUnitToTransitBucket(
  buckets: Record<string, MapTransitBucket>,
  pairKey: string,
  unit: MapTransitUnit
): void {
  const existing = buckets[pairKey];
  if (existing) {
    existing.units.push(unit);
    existing.occupantCount += Math.max(1, unit.memberIds.length);
    existing.isGroup =
      existing.occupantCount >= 2 || existing.units.some((u) => u.unitKind === "party");
    existing.tooltip = buildTransitBucketTooltip(existing.units);
    return;
  }
  const [nodeAId, nodeBId] = pairKey.split("|");
  const occupantCount = Math.max(1, unit.memberIds.length);
  const units = [unit];
  buckets[pairKey] = {
    pairKey,
    nodeAId,
    nodeBId,
    units,
    occupantCount,
    isGroup: occupantCount >= 2 || unit.unitKind === "party",
    tooltip: buildTransitBucketTooltip(units),
  };
}

function tryBuildVisibleTransitUnit(params: {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  memberIds: string[];
  waypoints: readonly string[];
  visibleEdges: readonly LocationEdge[];
  allEdges: readonly LocationEdge[];
  unlockLore: boolean;
  isLocationVisible: (locId: string | null | undefined) => boolean;
  characterRecords: Record<string, CharacterRecord>;
  locById: ReadonlyMap<string, LocationNode>;
}): MapTransitUnit | null {
  const {
    unitKind,
    unitId,
    unitLabel,
    memberIds,
    waypoints,
    visibleEdges,
    allEdges,
    unlockLore,
    isLocationVisible,
    characterRecords,
    locById,
  } = params;
  if (waypoints.length < 2) return null;
  const fromId = waypoints[0];
  const toId = waypoints[1];
  const matchingEdge = findVisibleTransitEdge(fromId, toId, visibleEdges, allEdges, unlockLore);
  const legVisible =
    unlockLore || (isLocationVisible(fromId) && isLocationVisible(toId) && Boolean(matchingEdge));
  if (!legVisible) return null;
  const memberNames = memberIds.map((mid) => characterRecords[mid]?.name || mid);
  const fromName = locById.get(fromId)?.name || fromId;
  const toName = locById.get(toId)?.name || toId;
  return {
    unitKind,
    unitId,
    unitLabel,
    memberIds,
    memberNames,
    fromId,
    toId,
    edgeId: matchingEdge?.id,
    pairKey: canonicalLocationPairKey(fromId, toId),
    summaryLabel: formatTransitUnitSummary(unitLabel, memberNames, fromName, toName, unitKind),
  };
}

export function computeVisibleMapPresence(params: {
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  parties: readonly PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  activeLocationId: string;
  unlockLore: boolean;
  revealedEdgeIds?: readonly string[];
  visitedLocationIds?: readonly string[];
}): VisibleMapPresenceModel {
  const {
    locations,
    edges,
    parties,
    characterStates,
    characterRecords = {},
    activeLocationId,
    unlockLore,
    revealedEdgeIds = [],
    visitedLocationIds,
  } = params;

  const locById = new Map(locations.map((l) => [l.id, l]));
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    [...edges],
    [...revealedEdgeIds]
  );

  const visibleEdges = unlockLore
    ? [...edges]
    : edges.filter((e) => isMovementEdgeRevealed(e, revealedIds, revealedPairs));

  let playerReachableIds: Set<string> | null = null;
  if (!unlockLore) {
    const startLocationId =
      locations.find((l) => l.is_starting_location)?.id ??
      locations[0]?.id ??
      activeLocationId;
    const effVisited =
      visitedLocationIds ??
      locations.filter((l) => l.is_visited).map((l) => l.id);
    playerReachableIds = computeNonSecretReachableLocationIds(
      [...locations],
      [...edges],
      {
        startLocationId,
        revealedEdgeIds: [...revealedEdgeIds],
        visitedLocationIds: [...effVisited],
        currentLocationId: activeLocationId,
      }
    );
  }

  const isLocationVisible = (locId: string | null | undefined): boolean => {
    if (!locId) return false;
    if (unlockLore) return true;
    return playerReachableIds ? playerReachableIds.has(locId) : false;
  };

  const partyByMemberId = buildPartyLookup(parties);
  const handledPartyTransitMemberIds = new Set<string>();
  const hiddenCharacterIds = new Set<string>();
  const visibleStationaryLocationByCharId: Record<string, string> = {};
  const stationaryByLocationId: Record<string, MapOccupantItem[]> = {};
  const visibleTransitUnits: MapTransitUnit[] = [];
  const visibleTransitByCharId: Record<string, MapTransitUnit> = {};
  const transitBucketsByPairKey: Record<string, MapTransitBucket> = {};

  const pushTransitUnit = (unit: MapTransitUnit) => {
    visibleTransitUnits.push(unit);
    for (const mid of unit.memberIds) visibleTransitByCharId[mid] = unit;
    addUnitToTransitBucket(transitBucketsByPairKey, unit.pairKey, unit);
  };

  // 1. Evaluate NPC party transit units
  for (const p of parties) {
    if (p.member_ids.includes(USER_PARTY_MEMBER_ID) || !p.movement_plan?.in_transit) continue;
    const memberIds = p.member_ids.filter((m) => m !== USER_PARTY_MEMBER_ID);
    for (const mid of memberIds) handledPartyTransitMemberIds.add(mid);
    const unit = tryBuildVisibleTransitUnit({
      unitKind: "party",
      unitId: p.id,
      unitLabel: p.name || "NPC Party",
      memberIds,
      waypoints: p.movement_plan.waypoints,
      visibleEdges,
      allEdges: edges,
      unlockLore,
      isLocationVisible,
      characterRecords,
      locById,
    });
    if (!unit) {
      for (const mid of memberIds) hiddenCharacterIds.add(mid);
      continue;
    }
    pushTransitUnit(unit);
  }

  // 2. Evaluate character states (stationary & solo transit)
  const partiesArr = [...parties];
  for (const [cid, st] of Object.entries(characterStates)) {
    if (cid === USER_PARTY_MEMBER_ID) continue;
    const charName = characterRecords[cid]?.name || cid;
    const inTransit = isCharacterInTransit(cid, partiesArr, characterStates);

    if (inTransit) {
      if (handledPartyTransitMemberIds.has(cid)) continue;
      const unit = st.movement_plan
        ? tryBuildVisibleTransitUnit({
            unitKind: "solo",
            unitId: cid,
            unitLabel: charName,
            memberIds: [cid],
            waypoints: st.movement_plan.waypoints,
            visibleEdges,
            allEdges: edges,
            unlockLore,
            isLocationVisible,
            characterRecords,
            locById,
          })
        : null;
      if (!unit) {
        hiddenCharacterIds.add(cid);
        continue;
      }
      pushTransitUnit(unit);
      continue;
    }

    // Stationary character
    if (!isLocationVisible(st.current_location_id)) {
      hiddenCharacterIds.add(cid);
      continue;
    }
    const party = partyByMemberId.get(cid);
    visibleStationaryLocationByCharId[cid] = st.current_location_id;
    const bucket = stationaryByLocationId[st.current_location_id] ?? [];
    bucket.push({
      id: cid,
      name: charName,
      locationId: st.current_location_id,
      locationName: locById.get(st.current_location_id)?.name,
      partyId: party?.id ?? null,
      partyName: party?.name ?? null,
      inTransit: false,
    });
    stationaryByLocationId[st.current_location_id] = bucket;
  }

  return {
    playerReachableIds,
    visibleEdges,
    hiddenCharacterIds,
    visibleStationaryLocationByCharId,
    stationaryByLocationId,
    visibleTransitUnits,
    visibleTransitByCharId,
    transitBucketsByPairKey,
  };
}

export function resolveActiveCampaignCharacterStates(
  bundle: CampaignStateBundle,
  primaryCharacterId?: string
): Record<string, CharacterStateSnapshot> {
  const primaryId = primaryCharacterId ?? bundle.campaign.character_id;
  const allStates = bundle.character_states ?? {};
  const withPrimary =
    allStates[primaryId] || !bundle.current_character_state
      ? allStates
      : { ...allStates, [primaryId]: bundle.current_character_state };
  const participantIds = bundle.campaign.participant_character_ids;
  if (!participantIds || participantIds.length === 0) return withPrimary;
  const allowed = new Set(participantIds);
  const filtered: Record<string, CharacterStateSnapshot> = {};
  for (const [cid, st] of Object.entries(withPrimary)) {
    if (cid === primaryId || allowed.has(cid)) {
      filtered[cid] = st;
    }
  }
  return filtered;
}

export function computeBundleMapPresence(
  bundle: CampaignStateBundle,
  effectiveStates?: Record<string, CharacterStateSnapshot>,
  extraRecords?: Record<string, CharacterRecord>
): VisibleMapPresenceModel {
  return computeVisibleMapPresence({
    locations: bundle.visible_locations ?? [],
    edges: bundle.visible_edges ?? [],
    parties: bundle.current_world_snapshot.parties ?? [],
    characterStates: effectiveStates ?? resolveActiveCampaignCharacterStates(bundle),
    characterRecords: { ...(extraRecords ?? {}), ...(bundle.character_records ?? {}) },
    activeLocationId: bundle.active_location.id,
    unlockLore: Boolean(bundle.campaign.world_settings?.unlock_lore),
    revealedEdgeIds: bundle.current_world_snapshot.revealed_edge_ids ?? [],
    visitedLocationIds: bundle.current_world_snapshot.visited_location_ids ?? [],
  });
}

export function resolveCharacterMapVisibility(params: {
  characterId: string;
  currentLocationId: string;
  parties: readonly PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  presence: VisibleMapPresenceModel;
  locationNameById: ReadonlyMap<string, string>;
}): CharacterMapVisibilityResult {
  const {
    characterId,
    currentLocationId,
    parties,
    characterStates,
    presence,
    locationNameById,
  } = params;

  const isInTransit = isCharacterInTransit(
    characterId,
    [...parties],
    characterStates
  );

  if (presence.hiddenCharacterIds.has(characterId)) {
    return {
      isVisibleOnMap: false,
      isInTransit,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: null,
    };
  }

  if (isInTransit) {
    const unit = presence.visibleTransitByCharId[characterId];
    if (!unit) {
      return {
        isVisibleOnMap: false,
        isInTransit: true,
        safeElsewhereLocationName: undefined,
        mapFocusTarget: null,
      };
    }
    return {
      isVisibleOnMap: true,
      isInTransit: true,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: {
        kind: "transit",
        fromLocationId: unit.fromId,
        toLocationId: unit.toId,
        edgeId: unit.edgeId,
      },
    };
  }

  const locVisible =
    !presence.playerReachableIds ||
    presence.playerReachableIds.has(currentLocationId);
  if (!locVisible) {
    return {
      isVisibleOnMap: false,
      isInTransit: false,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: null,
    };
  }

  return {
    isVisibleOnMap: true,
    isInTransit: false,
    safeElsewhereLocationName: locationNameById.get(currentLocationId),
    mapFocusTarget: { kind: "location", id: currentLocationId },
  };
}

export function projectFullMapPresence(
  presence: VisibleMapPresenceModel,
  params: {
    visibleLocationIds: ReadonlySet<string>;
    ghostLocationIds: ReadonlySet<string>;
    supernodes: ReadonlyArray<{
      containerId: string;
      descendantLocationIds: readonly string[];
    }>;
    locationVisibleNodeId: Record<string, string>;
    locationNameById?: ReadonlyMap<string, string>;
  }
): ProjectedMapPresenceModel {
  const {
    visibleLocationIds,
    ghostLocationIds,
    supernodes,
    locationVisibleNodeId,
    locationNameById,
  } = params;

  const locationOccupantsById: Record<string, MapOccupantItem[]> = {};
  for (const locId of visibleLocationIds) {
    const list = presence.stationaryByLocationId[locId];
    if (list && list.length > 0) {
      locationOccupantsById[locId] = list;
    }
  }

  const ghostOccupantsById: Record<string, MapOccupantItem[]> = {};
  for (const locId of ghostLocationIds) {
    const list = presence.stationaryByLocationId[locId];
    if (list && list.length > 0) {
      ghostOccupantsById[locId] = list;
    }
  }

  const supernodeIdSet = new Set(supernodes.map((s) => s.containerId));
  const supernodeOccupantsById: Record<string, MapOccupantItem[]> = {};
  for (const sn of supernodes) {
    const acc: MapOccupantItem[] = [];
    for (const descLocId of sn.descendantLocationIds) {
      const list = presence.stationaryByLocationId[descLocId];
      if (list && list.length > 0) {
        acc.push(...list);
      }
    }
    if (acc.length > 0) {
      supernodeOccupantsById[sn.containerId] = acc;
    }
  }

  const projectedTransitBucketsByPairKey: Record<string, MapTransitBucket> = {};
  for (const unit of presence.visibleTransitUnits) {
    const visFrom = locationVisibleNodeId[unit.fromId] ?? (ghostLocationIds.has(unit.fromId) ? unit.fromId : undefined);
    const visTo = locationVisibleNodeId[unit.toId] ?? (ghostLocationIds.has(unit.toId) ? unit.toId : undefined);
    if (!visFrom || !visTo) continue;

    if (visFrom === visTo) {
      if (supernodeIdSet.has(visFrom)) {
        const list = supernodeOccupantsById[visFrom] ?? [];
        const fromName = locationNameById?.get(unit.fromId) ?? unit.fromId;
        const toName = locationNameById?.get(unit.toId) ?? unit.toId;
        for (let i = 0; i < unit.memberIds.length; i++) {
          const mid = unit.memberIds[i];
          const mName = unit.memberNames[i] ?? mid;
          list.push({
            id: mid,
            name: mName,
            locationId: unit.fromId,
            locationName: fromName,
            partyId: unit.unitKind === "party" ? unit.unitId : null,
            partyName: unit.unitKind === "party" ? unit.unitLabel : null,
            inTransit: true,
            transitLabel: `In transit (${fromName} → ${toName})`,
          });
        }
        supernodeOccupantsById[visFrom] = list;
      }
      continue;
    }

    const fromRendered =
      visibleLocationIds.has(visFrom) ||
      supernodeIdSet.has(visFrom) ||
      ghostLocationIds.has(visFrom);
    const toRendered =
      visibleLocationIds.has(visTo) ||
      supernodeIdSet.has(visTo) ||
      ghostLocationIds.has(visTo);
    if (!fromRendered || !toRendered) continue;

    const projPairKey = canonicalLocationPairKey(visFrom, visTo);
    addUnitToTransitBucket(projectedTransitBucketsByPairKey, projPairKey, unit);
  }

  return {
    locationOccupantsById,
    ghostOccupantsById,
    supernodeOccupantsById,
    projectedTransitBucketsByPairKey,
  };
}

function runShortestVisiblePathBfs(
  startId: string,
  targetSet: ReadonlySet<string>,
  edges: readonly LocationEdge[],
  allowBlocked: boolean
): { firstHopId: string; hopCount: number } | null {
  const adj = new Map<string, string[]>();
  for (const e of edges) {
    if (!allowBlocked && e.is_blocked) continue;
    const list = adj.get(e.from_location_id);
    if (list) list.push(e.to_location_id);
    else adj.set(e.from_location_id, [e.to_location_id]);
  }

  const visited = new Set<string>([startId]);
  const firstHopByNode = new Map<string, string>();
  const depthByNode = new Map<string, number>([[startId, 0]]);
  const queue: string[] = [startId];

  for (let head = 0; head < queue.length; head++) {
    const cur = queue[head];
    const curDepth = depthByNode.get(cur) ?? 0;
    for (const nxt of adj.get(cur) ?? []) {
      if (visited.has(nxt)) continue;
      visited.add(nxt);
      const firstHop = cur === startId ? nxt : firstHopByNode.get(cur) ?? nxt;
      const nextDepth = curDepth + 1;
      firstHopByNode.set(nxt, firstHop);
      depthByNode.set(nxt, nextDepth);
      if (targetSet.has(nxt)) {
        return { firstHopId: firstHop, hopCount: nextDepth };
      }
      queue.push(nxt);
    }
  }
  return null;
}

export function computeMinimapHoverHighlight(params: {
  hoveredCharacterId: string | null | undefined;
  activeLocationId: string;
  neighborIds: readonly string[];
  presence: VisibleMapPresenceModel;
}): MinimapHoverHighlight | null {
  const { hoveredCharacterId, activeLocationId, neighborIds, presence } = params;
  if (!hoveredCharacterId || presence.hiddenCharacterIds.has(hoveredCharacterId)) {
    return null;
  }

  const neighborSet = new Set(neighborIds);
  const transitUnit = presence.visibleTransitByCharId[hoveredCharacterId];
  if (transitUnit) {
    if (transitUnit.fromId === activeLocationId && neighborSet.has(transitUnit.toId)) {
      return { kind: "transit-ray", neighborId: transitUnit.toId };
    }
    if (transitUnit.toId === activeLocationId && neighborSet.has(transitUnit.fromId)) {
      return { kind: "transit-ray", neighborId: transitUnit.fromId };
    }
    const targetSet = new Set([transitUnit.fromId, transitUnit.toId]);
    const path =
      runShortestVisiblePathBfs(activeLocationId, targetSet, presence.visibleEdges, false) ??
      runShortestVisiblePathBfs(activeLocationId, targetSet, presence.visibleEdges, true);
    if (path && neighborSet.has(path.firstHopId)) {
      return {
        kind: "route-to",
        firstHopNeighborId: path.firstHopId,
        hopCount: path.hopCount,
      };
    }
    return null;
  }

  const stationaryLocId = presence.visibleStationaryLocationByCharId[hoveredCharacterId];
  if (!stationaryLocId) return null;

  if (stationaryLocId === activeLocationId || neighborSet.has(stationaryLocId)) {
    return { kind: "node", locationId: stationaryLocId };
  }

  const targetSet = new Set([stationaryLocId]);
  const path =
    runShortestVisiblePathBfs(activeLocationId, targetSet, presence.visibleEdges, false) ??
    runShortestVisiblePathBfs(activeLocationId, targetSet, presence.visibleEdges, true);
  if (path && neighborSet.has(path.firstHopId)) {
    return {
      kind: "route-to",
      firstHopNeighborId: path.firstHopId,
      hopCount: path.hopCount,
    };
  }
  return null;
}

export function computeMinimapTransitBadgePoint(
  center: { x: number; y: number },
  neighborPt: { x: number; y: number },
  slot: CompassDirection,
  bounds: { minX?: number; maxX?: number; minY?: number; maxY?: number } = {}
): { x: number; y: number } {
  const minX = bounds.minX ?? 10;
  const maxX = bounds.maxX ?? 320;
  const minY = bounds.minY ?? 10;
  const maxY = bounds.maxY ?? 226;

  const midX = (center.x + neighborPt.x) / 2;
  const midY = (center.y + neighborPt.y) / 2;
  const dx = neighborPt.x - center.x;
  const dy = neighborPt.y - center.y;
  const len = Math.hypot(dx, dy);

  let rawX = midX;
  let rawY = midY;
  if (slot === "N" || slot === "S") {
    // Ray label is placed at midX + 8; offset transit badge on the opposite (left) side
    rawX = midX - 11;
    rawY = slot === "N" ? midY + 4 : midY - 4;
  } else if (len > 1e-3) {
    // Ray label sits above midpoint (midY - 4); choose downward normal (ny >= 0)
    let nx = -dy / len;
    let ny = dx / len;
    if (ny < 0) {
      nx = -nx;
      ny = -ny;
    }
    rawX = midX + nx * 11;
    rawY = midY + ny * 11;
  }

  return {
    x: +Math.max(minX, Math.min(maxX, rawX)).toFixed(2),
    y: +Math.max(minY, Math.min(maxY, rawY)).toFixed(2),
  };
}

export function computeFullMapTransitBadgePoint(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  midX: number,
  midY: number,
  showLabel: boolean
): { x: number; y: number } {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.hypot(dx, dy);
  const offset = showLabel ? 17 : 11;
  if (len < 1e-3) {
    return { x: midX, y: midY - offset };
  }
  let nx = -dy / len;
  let ny = dx / len;
  // Prefer placing badge cleanly above horizontal edges (negative Y)
  if (Math.abs(ny) > 0.25 && ny > 0) {
    nx = -nx;
    ny = -ny;
  }
  return {
    x: +(midX + nx * offset).toFixed(2),
    y: +(midY + ny * offset).toFixed(2),
  };
}

export function formatOccupantsSummaryText(occupants: readonly MapOccupantItem[]): string {
  return occupants
    .map((o) =>
      o.inTransit && o.transitLabel
        ? `${o.name} (${o.transitLabel})`
        : o.partyName
        ? `${o.name} (${o.partyName})`
        : o.name
    )
    .join(", ");
}
