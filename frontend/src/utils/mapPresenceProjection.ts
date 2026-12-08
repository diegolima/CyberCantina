import type { CompassDirection, LocationEdge } from "../types";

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

export function canonicalLocationPairKey(a: string, b: string): string {
  return a <= b ? `${a}|${b}` : `${b}|${a}`;
}

export function buildTransitBucketTooltip(units: readonly MapTransitUnit[]): string {
  if (units.length === 1) {
    return `In transit: ${units[0].summaryLabel}`;
  }
  return `In transit (${units.length}): ${units.map((u) => u.summaryLabel).join("; ")}`;
}

export function addUnitToTransitBucket(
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
    rawX = midX - 11;
    rawY = slot === "N" ? midY + 4 : midY - 4;
  } else if (len > 1e-3) {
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
