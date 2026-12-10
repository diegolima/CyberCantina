import type {
  CompassDirection,
  LocationContainer,
  LocationNode,
  NeighborLocationView,
} from "../../types";
import {
  canonicalLocationPairKey,
  type MapOccupantItem,
  type MapTransitUnit,
  type MinimapHoverHighlight,
  type VisibleMapPresenceModel,
} from "../../utils/mapPresence";
import { formatDistanceCompact } from "../../utils/spatialDistance";
import { COMPASS_ORDER, inferCompassDirection } from "../map/topologyProjection";
import {
  doesEdgeCrossContainer,
  isSameContainerLocation,
} from "./miniMapGeometry";

export type MiniMapNeighbor = NeighborLocationView & { slot: CompassDirection };

export type MiniMapSelectionState =
  | { kind: "location"; id: string }
  | { kind: "cluster"; slot: CompassDirection };

export interface MiniMapSlotGroup {
  kind: "single" | "cluster";
  slot: CompassDirection;
  neighbors: MiniMapNeighbor[];
  minDistanceMeters: number;
  maxDistanceMeters: number;
  allBlocked: boolean;
  someBlocked: boolean;
  allUnvisited: boolean;
  someUnvisited: boolean;
  allSameContainer: boolean;
  anyCrossesContainer: boolean;
}

export interface MergedSlotTransitBucket {
  units: MapTransitUnit[];
  occupantCount: number;
  isGroup: boolean;
  tooltip: string;
}

/**
 * Deduplicate immediate 1-hop neighbors by destination without the legacy 8-exit cap
 * or compass-slot spillover so multi-edge exits stay on their true direction.
 */
export function buildAllImmediateNeighbors(
  neighborLocations: readonly NeighborLocationView[],
  activeLocId: string
): MiniMapNeighbor[] {
  const seen = new Set<string>();
  const list: MiniMapNeighbor[] = [];
  for (const nb of neighborLocations) {
    if (nb.destination.id === activeLocId || seen.has(nb.destination.id)) {
      continue;
    }
    seen.add(nb.destination.id);
    const slot =
      nb.compass_direction && COMPASS_ORDER.includes(nb.compass_direction)
        ? nb.compass_direction
        : inferCompassDirection(nb.compass_direction, nb.direction_label);
    list.push({ ...nb, slot });
  }
  return list.sort((a, b) => {
    const slotDiff =
      COMPASS_ORDER.indexOf(a.slot) - COMPASS_ORDER.indexOf(b.slot);
    if (slotDiff !== 0) return slotDiff;
    return a.destination.name.localeCompare(b.destination.name);
  });
}

/**
 * Group all deduplicated 1-hop neighbors by compass slot (`N..NW`) so slots with
 * 2+ destinations collapse onto one minimap cluster node while single exits stay direct.
 */
export function buildMiniMapSlotGroups(params: {
  activeLoc: LocationNode;
  neighbors: readonly MiniMapNeighbor[];
  containerMap: Map<string, LocationContainer>;
}): MiniMapSlotGroup[] {
  const { activeLoc, neighbors, containerMap } = params;
  const bySlot = new Map<CompassDirection, MiniMapNeighbor[]>();
  for (const nb of neighbors) {
    const bucket = bySlot.get(nb.slot);
    if (bucket) {
      bucket.push(nb);
    } else {
      bySlot.set(nb.slot, [nb]);
    }
  }

  const activeContId = activeLoc.container_id ?? null;
  const groups: MiniMapSlotGroup[] = [];
  for (const slot of COMPASS_ORDER) {
    const bucket = bySlot.get(slot);
    if (!bucket || bucket.length === 0) continue;
    const distances = bucket.map((n) => n.distance_meters);
    const minDistanceMeters = Math.min(...distances);
    const maxDistanceMeters = Math.max(...distances);
    const allBlocked = bucket.every((n) => n.is_blocked);
    const someBlocked = bucket.some((n) => n.is_blocked);
    const allUnvisited = bucket.every((n) => n.destination.is_visited === false);
    const someUnvisited = bucket.some((n) => n.destination.is_visited === false);
    const allSameContainer = Boolean(
      activeContId &&
        bucket.every((n) =>
          isSameContainerLocation(
            n.destination.container_id,
            activeContId,
            containerMap
          )
        )
    );
    const anyCrossesContainer = bucket.some((n) =>
      doesEdgeCrossContainer(n.destination.container_id, activeContId, containerMap)
    );

    groups.push({
      kind: bucket.length > 1 ? "cluster" : "single",
      slot,
      neighbors: bucket,
      minDistanceMeters,
      maxDistanceMeters,
      allBlocked,
      someBlocked,
      allUnvisited,
      someUnvisited,
      allSameContainer,
      anyCrossesContainer,
    });
  }
  return groups;
}

/** Format compact distance or range label for a minimap ray (`SW · 120m` / `SW · 10m–45m`). */
export function formatSlotDistanceSummary(group: MiniMapSlotGroup): string {
  const minText = formatDistanceCompact(group.minDistanceMeters);
  if (group.minDistanceMeters === group.maxDistanceMeters) {
    return `${group.slot} · ${minText}`;
  }
  const maxText = formatDistanceCompact(group.maxDistanceMeters);
  return `${group.slot} · ${minText}–${maxText}`;
}

/** Collect deduplicated stationary occupants across every destination in a minimap slot. */
export function collectSlotStationaryOccupants(
  group: MiniMapSlotGroup,
  mapPresence?: VisibleMapPresenceModel
): MapOccupantItem[] {
  if (!mapPresence) return [];
  const seen = new Set<string>();
  const out: MapOccupantItem[] = [];
  for (const nb of group.neighbors) {
    const items = mapPresence.stationaryByLocationId[nb.destination.id] ?? [];
    for (const item of items) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        out.push(item);
      }
    }
  }
  return out;
}

/** Merge mid-ray in-transit character buckets across every edge sharing a minimap slot. */
export function collectSlotTransitBucket(
  group: MiniMapSlotGroup,
  activeLocId: string,
  mapPresence?: VisibleMapPresenceModel
): MergedSlotTransitBucket | null {
  if (!mapPresence) return null;
  const matchedBuckets = [];
  const seenUnits = new Set<string>();
  const units: MapTransitUnit[] = [];
  let occupantCount = 0;
  for (const nb of group.neighbors) {
    const pairKey = canonicalLocationPairKey(activeLocId, nb.destination.id);
    const bucket = mapPresence.transitBucketsByPairKey[pairKey];
    if (!bucket) continue;
    matchedBuckets.push(bucket);
    for (const unit of bucket.units) {
      if (!seenUnits.has(unit.unitId)) {
        seenUnits.add(unit.unitId);
        units.push(unit);
        occupantCount += unit.memberIds.length || 1;
      }
    }
  }
  if (matchedBuckets.length === 0 || units.length === 0) return null;
  if (matchedBuckets.length === 1) {
    return {
      units,
      occupantCount: matchedBuckets[0].occupantCount,
      isGroup: matchedBuckets[0].isGroup,
      tooltip: matchedBuckets[0].tooltip,
    };
  }
  return {
    units,
    occupantCount,
    isGroup: occupantCount >= 2 || units.some((u) => u.unitKind === "party"),
    tooltip: `In transit (${occupantCount}): ${units.map((u) => u.summaryLabel).join("; ")}`,
  };
}

/** Find which minimap slot group contains a hovered character's destination/route/transit target. */
export function resolveHighlightedSlotGroup(
  hoverHighlight: MinimapHoverHighlight | null,
  slots: readonly MiniMapSlotGroup[]
): MiniMapSlotGroup | undefined {
  if (!hoverHighlight) return undefined;
  const targetId =
    hoverHighlight.kind === "route-to"
      ? hoverHighlight.firstHopNeighborId
      : hoverHighlight.kind === "transit-ray"
      ? hoverHighlight.neighborId
      : hoverHighlight.locationId;
  return slots.find((g) => g.neighbors.some((nb) => nb.destination.id === targetId));
}
