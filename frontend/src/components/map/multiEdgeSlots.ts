import type { CompassDirection, LocationEdge, LocationNode } from "../../types";

export interface PortConnectionPreview {
  edgeId: string;
  edgeIds?: string[];
  fromLocationId: string;
  fromSlot: CompassDirection;
  toLocationId: string;
  toLocationName: string;
  toLocationNames?: string[];
  targetKind: "location" | "container" | "ghost";
  targetNodeId: string;
  targetSlot: CompassDirection | null;
  targetContainerName?: string;
  edgePairKey: string | null;
  edgePairKeys?: string[];
  targetNodeIds?: string[];
  tooltipText: string;
}

export interface PortPreviewTopologySlice {
  visibleLocations: ReadonlyArray<{ id: string }>;
  visibleSupernodes: ReadonlyArray<{ container: { id: string; name: string } }>;
  ghostExternalNodes: ReadonlyArray<{ destination: { id: string } }>;
  projectedEdges: ReadonlyArray<{
    sourceNodeId: string;
    targetNodeId: string;
    rawEdge: { id: string };
    groupedEdges?: ReadonlyArray<{ id: string }>;
  }>;
  ghostEdges: ReadonlyArray<unknown>;
}

const COMPASS_SLOTS_ORDER: CompassDirection[] = [
  "N",
  "NE",
  "E",
  "SE",
  "S",
  "SW",
  "W",
  "NW",
];

/** Default symmetric half-wedge (< 22.5° compass sector boundary) for fanned siblings. */
export const DEFAULT_FAN_HALF_SPREAD_RAD = (18 * Math.PI) / 180;
/** Default minimum angular separation between adjacent siblings sharing a sector. */
export const DEFAULT_FAN_MIN_STEP_RAD = (9 * Math.PI) / 180;

export interface FannedRayOffset {
  angle: number;
  targetLength: number;
}

/**
 * Compute symmetric fanned ray angles & extended lengths for `count` siblings
 * radiating along `baseAngle`. Keeps separation >= `minStepRad` (9°) even when
 * edge distances differ (10m vs 400m), cap-centering within `±halfSpreadRad`
 * when small and extending lengths cleanly when chords saturate.
 */
export function computeFannedRayOffsets(params: {
  count: number;
  baseAngle: number;
  baseLengths: readonly number[];
  halfSpreadRad?: number;
  minStepRad?: number;
  minChordPx?: number;
}): FannedRayOffset[] {
  const {
    count,
    baseAngle,
    baseLengths,
    halfSpreadRad = DEFAULT_FAN_HALF_SPREAD_RAD,
    minStepRad: _minStepRad = DEFAULT_FAN_MIN_STEP_RAD,
    minChordPx = 96,
  } = params;
  if (count <= 0) return [];
  if (count === 1) {
    return [{ angle: baseAngle, targetLength: baseLengths[0] ?? 180 }];
  }

  // Keep all siblings strictly inside ±halfSpreadRad (±18°) of their compass sector.
  const step = (2 * halfSpreadRad) / Math.max(count - 1, 1);
  const totalArc = step * (count - 1);

  const offsets: FannedRayOffset[] = [];
  for (let idx = 0; idx < count; idx += 1) {
    const rawOffset = -totalArc / 2 + idx * step;
    const clampedLen = Math.max(1, baseLengths[idx] ?? 180);
    // Only extend siblings whose adjacent neighbor shares a close distance tier (< 40px delta);
    // mixed-distance rays (e.g., 10m vs 400m) keep their distinct metric depth.
    const prevSameTier =
      idx > 0 && Math.abs((baseLengths[idx - 1] ?? clampedLen) - clampedLen) < 40;
    const nextSameTier =
      idx + 1 < count &&
      Math.abs((baseLengths[idx + 1] ?? clampedLen) - clampedLen) < 40;
    const sharesDistanceTier = prevSameTier || nextSameTier;
    const chordNeededLen =
      step > 1e-4 ? minChordPx / (2 * Math.sin(step / 2)) : clampedLen;
    const minSameTierExt = sharesDistanceTier ? Math.min(chordNeededLen, 620) : clampedLen;
    offsets.push({
      angle: baseAngle + rawOffset,
      targetLength: Math.max(clampedLen, minSameTierExt),
    });
  }

  // Ensure mixed-distance pairs (sorted shorter -> longer) clear `minChordPx` radially
  // without bloating the shortest node or pushing siblings outside the ±18° compass wedge.
  const orderByLen = offsets
    .map((_, idx) => idx)
    .sort((a, b) => offsets[a].targetLength - offsets[b].targetLength || a - b);
  for (let p = 0; p < orderByLen.length; p += 1) {
    const i = orderByLen[p];
    const xi = Math.cos(offsets[i].angle) * offsets[i].targetLength;
    const yi = Math.sin(offsets[i].angle) * offsets[i].targetLength;
    for (let q = p + 1; q < orderByLen.length; q += 1) {
      const j = orderByLen[q];
      const uxj = Math.cos(offsets[j].angle);
      const uyj = Math.sin(offsets[j].angle);
      const xj = uxj * offsets[j].targetLength;
      const yj = uyj * offsets[j].targetLength;
      if (Math.hypot(xj - xi, yj - yi) >= minChordPx) continue;
      const proj = xi * uxj + yi * uyj;
      const perpSq = Math.max(0, xi * xi + yi * yi - proj * proj);
      if (perpSq < minChordPx * minChordPx) {
        const needed = proj + Math.sqrt(minChordPx * minChordPx - perpSq);
        offsets[j].targetLength = Math.max(offsets[j].targetLength, needed);
      }
    }
  }
  return offsets;
}

/**
 * Map occupied compass directions on a location to destination summaries
 * (supporting multi-edge ports like "Dest A + 1 more").
 */
export function getMultiEdgeOccupiedPorts(
  locationId: string,
  edges: LocationEdge[],
  locationMap: Map<string, LocationNode>,
  excludeEdgeId?: string
): Map<CompassDirection, string> {
  const bySlot = new Map<CompassDirection, string[]>();
  for (const edge of edges) {
    if (edge.from_location_id !== locationId) continue;
    if (excludeEdgeId && edge.id === excludeEdgeId) continue;
    const dir = edge.compass_direction;
    if (!dir || !COMPASS_SLOTS_ORDER.includes(dir)) continue;
    const name = locationMap.get(edge.to_location_id)?.name ?? edge.to_location_id;
    const list = bySlot.get(dir);
    if (list) {
      if (!list.includes(name)) list.push(name);
    } else {
      bySlot.set(dir, [name]);
    }
  }
  const summary = new Map<CompassDirection, string>();
  for (const [slot, names] of bySlot.entries()) {
    summary.set(
      slot,
      names.length > 1 ? `${names[0]} + ${names.length - 1} more` : names[0]
    );
  }
  return summary;
}

interface SinglePortResolved {
  edge: LocationEdge;
  toLocationId: string;
  toLocationName: string;
  targetKind: "location" | "container" | "ghost";
  targetNodeId: string;
  targetSlot: CompassDirection | null;
  targetContainerName?: string;
  edgePairKey: string;
  singleTooltip: string;
}

function resolveSingleOutgoingTarget(
  edge: LocationEdge,
  locationId: string,
  slot: CompassDirection,
  edges: LocationEdge[],
  projectedTopology: PortPreviewTopologySlice,
  locationMap: Map<string, LocationNode>
): SinglePortResolved | null {
  const toLocationId = edge.to_location_id;
  const toLocationName = locationMap.get(toLocationId)?.name ?? toLocationId;
  const reciprocal = edges.find(
    (e) => e.from_location_id === toLocationId && e.to_location_id === locationId
  );
  const reciprocalSlot =
    reciprocal?.compass_direction &&
    COMPASS_SLOTS_ORDER.includes(reciprocal.compass_direction)
      ? reciprocal.compass_direction
      : null;

  // 1. Direct visible location in the current view
  if (projectedTopology.visibleLocations.some((l) => l.id === toLocationId)) {
    const edgePairKey = [locationId, toLocationId].sort().join("<->");
    const singleTooltip = reciprocalSlot
      ? `${slot} → ${toLocationName} (${reciprocalSlot})`
      : `${slot} → ${toLocationName}`;
    return {
      edge,
      toLocationId,
      toLocationName,
      targetKind: "location",
      targetNodeId: toLocationId,
      targetSlot: reciprocalSlot,
      edgePairKey,
      singleTooltip,
    };
  }

  // 2. Shared external ghost node in the current view
  if (
    projectedTopology.ghostExternalNodes.some(
      (g) => g.destination.id === toLocationId
    )
  ) {
    const edgePairKey = `ghost:${[locationId, toLocationId].sort().join("<->")}`;
    const singleTooltip = reciprocalSlot
      ? `${slot} → ${toLocationName} (${reciprocalSlot} · external)`
      : `${slot} → ${toLocationName} (external)`;
    return {
      edge,
      toLocationId,
      toLocationName,
      targetKind: "ghost",
      targetNodeId: toLocationId,
      targetSlot: null,
      edgePairKey,
      singleTooltip,
    };
  }

  // 3. Cross-boundary link terminating inside a visible container supernode
  const matchedProjected = projectedTopology.projectedEdges.find((pe) => {
    const involvesLocation =
      pe.sourceNodeId === locationId || pe.targetNodeId === locationId;
    if (!involvesLocation) return false;
    return (
      pe.rawEdge.id === edge.id ||
      Boolean(pe.groupedEdges?.some((ge) => ge.id === edge.id))
    );
  });
  if (matchedProjected) {
    const otherNodeId =
      matchedProjected.sourceNodeId === locationId
        ? matchedProjected.targetNodeId
        : matchedProjected.sourceNodeId;
    const matchedSupernode = projectedTopology.visibleSupernodes.find(
      (sn) => sn.container.id === otherNodeId
    );
    if (matchedSupernode) {
      const containerName = matchedSupernode.container.name;
      const edgePairKey = [
        matchedProjected.sourceNodeId,
        matchedProjected.targetNodeId,
      ]
        .sort()
        .join("<->");
      const singleTooltip = reciprocalSlot
        ? `${slot} → ${toLocationName} (${reciprocalSlot}, inside ${containerName})`
        : `${slot} → ${toLocationName} (inside ${containerName})`;
      return {
        edge,
        toLocationId,
        toLocationName,
        targetKind: "container",
        targetNodeId: otherNodeId,
        targetSlot: null,
        targetContainerName: containerName,
        edgePairKey,
        singleTooltip,
      };
    }
  }

  return null;
}

/** Return outgoing edges on `(locationId, slot)` in deterministic order for port gestures & cycling. */
export function getSortedOutgoingEdgesOnSlot(
  locationId: string,
  slot: CompassDirection,
  edges: readonly LocationEdge[],
  locationMap?: Map<string, LocationNode>
): LocationEdge[] {
  return edges
    .filter((e) => e.from_location_id === locationId && e.compass_direction === slot)
    .sort((a, b) => {
      if (locationMap) {
        const na = locationMap.get(a.to_location_id)?.name ?? a.to_location_id;
        const nb = locationMap.get(b.to_location_id)?.name ?? b.to_location_id;
        const nameCmp = na.localeCompare(nb);
        if (nameCmp !== 0) return nameCmp;
      }
      return a.id.localeCompare(b.id);
    });
}

/** Return sorted outgoing edges on `(locationId, slot)` and advance cyclic selection. */
export function advanceCycleSlotEdge(
  outgoingEdges: readonly LocationEdge[],
  currentEdgeId: string | null | undefined,
  locationMap: Map<string, LocationNode>
): { edge: LocationEdge; index: number; destName: string } | null {
  if (outgoingEdges.length === 0) return null;
  const currIdx = outgoingEdges.findIndex((e) => e.id === currentEdgeId);
  const index = currIdx >= 0 ? (currIdx + 1) % outgoingEdges.length : 0;
  const edge = outgoingEdges[index];
  const destName = locationMap.get(edge.to_location_id)?.name ?? edge.to_location_id;
  return { edge, index, destName };
}

/**
 * Resolve all opposite-end visual targets for an occupied outgoing compass port on a location.
 * Supports multi-edge ports sharing the same `(locationId, slot)` direction.
 */
export function resolveMultiEdgePortPreview(params: {
  locationId: string;
  slot: CompassDirection;
  edges: LocationEdge[];
  projectedTopology: PortPreviewTopologySlice;
  locationMap: Map<string, LocationNode>;
}): PortConnectionPreview | null {
  const { locationId, slot, edges, projectedTopology, locationMap } = params;
  const outgoingEdges = getSortedOutgoingEdgesOnSlot(
    locationId,
    slot,
    edges,
    locationMap
  );
  if (outgoingEdges.length === 0) return null;

  const resolvedList = outgoingEdges
    .map((e) =>
      resolveSingleOutgoingTarget(
        e,
        locationId,
        slot,
        edges,
        projectedTopology,
        locationMap
      )
    )
    .filter((item): item is SinglePortResolved => item !== null);
  if (resolvedList.length === 0) return null;

  const primary = resolvedList[0];
  const edgeIds = resolvedList.map((r) => r.edge.id);
  const edgePairKeys = Array.from(new Set(resolvedList.map((r) => r.edgePairKey)));
  const targetNodeIds = Array.from(new Set(resolvedList.map((r) => r.targetNodeId)));
  const toLocationNames = resolvedList.map((r) => r.toLocationName);

  const tooltipText =
    resolvedList.length === 1
      ? primary.singleTooltip
      : `${slot} (${resolvedList.length}) → ${toLocationNames.join(", ")}`;

  return {
    edgeId: primary.edge.id,
    edgeIds,
    fromLocationId: locationId,
    fromSlot: slot,
    toLocationId: primary.toLocationId,
    toLocationName: primary.toLocationName,
    toLocationNames,
    targetKind: primary.targetKind,
    targetNodeId: primary.targetNodeId,
    targetSlot: resolvedList.length === 1 ? primary.targetSlot : null,
    targetContainerName: primary.targetContainerName,
    edgePairKey: primary.edgePairKey,
    edgePairKeys,
    targetNodeIds,
    tooltipText,
  };
}
