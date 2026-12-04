import type {
  CompassDirection,
  EdgeDistanceMode,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  clampEdgeSpeedModifier,
  MAX_EDGE_OBSTACLE_LENGTH,
  MAX_EDGE_OBSTACLES,
  MAX_EDGE_TRAVEL_MODE_LENGTH,
} from "../../../utils/spatialDistance";
import {
  estimateImpliedEdgeDistance,
  type ConsistencyAnalysisOptions,
  type ReconciliationAdjustment,
} from "../spatialConsistency";
import { getDescendantContainerIds } from "../mapValidation";
import {
  clampEdgeDistanceMeters,
  DEFAULT_EXTERIOR_DISTANCE_METERS,
  DEFAULT_FALLBACK_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  makeUniqueId,
  OPPOSITE_COMPASS,
} from "../topologyProjection";

export interface EdgePairPatch {
  distance_meters?: number;
  speed_modifier?: number;
  travel_mode?: string | null;
  obstacles?: string[];
  is_blocked?: boolean;
  is_secret?: boolean;
  distance_mode?: EdgeDistanceMode;
  is_vertical?: boolean;
  direction_label?: string;
  reciprocal_direction_label?: string;
  compass_direction?: CompassDirection;
  reciprocal_compass_direction?: CompassDirection;
}

/** Apply proposed flexible distance adjustments across primary and reciprocal edges. */
export function applyAdjustmentsToEdges(
  edges: readonly LocationEdge[],
  adjustments: readonly ReconciliationAdjustment[]
): { edges: LocationEdge[]; adjustedPairs: number } {
  if (adjustments.length === 0) {
    return { edges: edges as LocationEdge[], adjustedPairs: 0 };
  }
  const targetMetersByEdgeId = new Map<string, number>();
  for (const adj of adjustments) {
    targetMetersByEdgeId.set(adj.edgeId, adj.proposedMeters);
    if (adj.reciprocalEdgeId) {
      targetMetersByEdgeId.set(adj.reciprocalEdgeId, adj.proposedMeters);
    }
  }
  let anyChanged = false;
  const nextEdges = edges.map((e) => {
    const nextMeters = targetMetersByEdgeId.get(e.id);
    if (nextMeters !== undefined && nextMeters !== e.distance_meters) {
      anyChanged = true;
      return { ...e, distance_meters: nextMeters };
    }
    return e;
  });
  return {
    edges: anyChanged ? nextEdges : (edges as LocationEdge[]),
    adjustedPairs: anyChanged ? adjustments.length : 0,
  };
}

/**
 * Pure helper to move a single directed edge's outgoing compass port to an empty slot
 * on its source location without touching the reciprocal edge.
 */
export function reassignEdgeCompassSlot(
  edges: LocationEdge[],
  edgeId: string,
  nextSlot: CompassDirection
): {
  edges: LocationEdge[];
  changed: boolean;
  reason?: string;
} {
  const target = edges.find((e) => e.id === edgeId);
  if (!target) {
    return { edges, changed: false, reason: "Link no longer exists." };
  }
  if (target.compass_direction === nextSlot) {
    return { edges, changed: false };
  }
  const conflict = edges.find(
    (e) =>
      e.id !== edgeId &&
      e.from_location_id === target.from_location_id &&
      e.compass_direction === nextSlot
  );
  if (conflict) {
    return {
      edges,
      changed: false,
      reason: `Port ${nextSlot} is already occupied — choose an empty port.`,
    };
  }
  return {
    changed: true,
    edges: edges.map((e) =>
      e.id === edgeId ? { ...e, compass_direction: nextSlot } : e
    ),
  };
}

export function normalizeObstacleList(raw: readonly string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const entry of raw) {
    const cleaned = entry
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, MAX_EDGE_OBSTACLE_LENGTH);
    if (!cleaned) continue;
    const key = cleaned.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(cleaned);
    if (out.length >= MAX_EDGE_OBSTACLES) break;
  }
  return out;
}

export function normalizeTravelModeInput(raw: string | null): string | null {
  if (raw === null) return null;
  const cleaned = raw.replace(/\s+/g, " ").trim().slice(0, MAX_EDGE_TRAVEL_MODE_LENGTH);
  return cleaned || null;
}

/** Resolve a node or container supernode to its active gateway location and candidate members. */
export function resolveNodeConnectionEndpoint(params: {
  kind: "location" | "container";
  id: string;
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  dynamicPortalIds: Set<string>;
}): {
  loc: LocationNode | null;
  container: LocationContainer | null;
  candidates: LocationNode[];
} {
  const {
    kind,
    id,
    locationMap,
    containerMap,
    workingContainers,
    workingLocations,
    dynamicPortalIds,
  } = params;
  if (kind === "location") {
    return {
      loc: locationMap.get(id) ?? null,
      container: null,
      candidates: [],
    };
  }
  const subIds = getDescendantContainerIds(id, workingContainers);
  const inside = workingLocations.filter(
    (l) => l.container_id != null && subIds.has(l.container_id)
  );
  const portal =
    inside.find((l) => dynamicPortalIds.has(l.id)) ?? inside[0] ?? null;
  return {
    loc: portal,
    container: containerMap.get(id) ?? null,
    candidates: inside,
  };
}

/** Build the forward/reverse LocationEdge pair respecting an explicit or auto-resolved target slot. */
export function buildBidirectionalEdgePair(params: {
  worldId: string;
  fromLoc: LocationNode;
  toLoc: LocationNode;
  direction: CompassDirection;
  targetDirection?: CompassDirection;
  distanceMeters: number;
  bidirectional: boolean;
}): LocationEdge[] {
  const {
    worldId,
    fromLoc,
    toLoc,
    direction,
    targetDirection,
    distanceMeters,
    bidirectional,
  } = params;
  const revSlot = targetDirection ?? OPPOSITE_COMPASS[direction];
  const edges: LocationEdge[] = [
    {
      id: makeUniqueId("edge_fwd"),
      world_id: worldId,
      from_location_id: fromLoc.id,
      to_location_id: toLoc.id,
      direction_label: `Passage to ${toLoc.name}`,
      compass_direction: direction,
      distance_meters: distanceMeters,
      speed_modifier: 1,
      travel_mode: null,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    },
  ];
  if (bidirectional) {
    edges.push({
      id: makeUniqueId("edge_rev"),
      world_id: worldId,
      from_location_id: toLoc.id,
      to_location_id: fromLoc.id,
      direction_label: `Return to ${fromLoc.name}`,
      compass_direction: revSlot,
      distance_meters: distanceMeters,
      speed_modifier: 1,
      travel_mode: null,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    });
  }
  return edges;
}

/**
 * Resolve default distance for a newly created edge: uses existing loop/anchor geometry
 * when both endpoints already share a 2D coordinate frame, falling back to container defaults otherwise.
 */
export function resolveDefaultNewEdgeDistance(params: {
  fromLoc: LocationNode;
  toLoc: LocationNode;
  sourceKind: "location" | "container";
  targetKind: "location" | "container";
  explicitDistanceMeters?: number;
  sourceCompass?: CompassDirection;
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  options?: ConsistencyAnalysisOptions;
}): { distanceMeters: number; fromGeometry: boolean } {
  const {
    fromLoc,
    toLoc,
    sourceKind,
    targetKind,
    explicitDistanceMeters,
    sourceCompass,
    scopeContainerId,
    containers,
    locations,
    edges,
    options,
  } = params;
  const fallbackMeters =
    fromLoc.container_id && fromLoc.container_id === toLoc.container_id
      ? DEFAULT_INTERIOR_DISTANCE_METERS
      : fromLoc.container_id !== toLoc.container_id ||
        sourceKind === "container" ||
        targetKind === "container" ||
        fromLoc.is_hub ||
        toLoc.is_hub
      ? DEFAULT_EXTERIOR_DISTANCE_METERS
      : DEFAULT_FALLBACK_DISTANCE_METERS;
  if (explicitDistanceMeters !== undefined) {
    return {
      distanceMeters: clampEdgeDistanceMeters(explicitDistanceMeters, fallbackMeters),
      fromGeometry: false,
    };
  }
  const implied = estimateImpliedEdgeDistance({
    fromLocationId: fromLoc.id,
    toLocationId: toLoc.id,
    scopeContainerId,
    containers,
    locations,
    edges,
    sourceCompass,
    options,
  });
  if (implied) {
    return {
      distanceMeters: clampEdgeDistanceMeters(implied.distanceMeters, fallbackMeters),
      fromGeometry: true,
    };
  }
  return { distanceMeters: fallbackMeters, fromGeometry: false };
}

/** Pure core for patching a primary edge and its reciprocal counterpart simultaneously. */
export function applyEdgePairPatchToEdges(
  workingEdges: readonly LocationEdge[],
  edgeId: string,
  patch: EdgePairPatch
): {
  nextEdges: LocationEdge[];
  changed: boolean;
  affectsConsistency: boolean;
  conflictNotice: string | null;
} {
  const target = workingEdges.find((e) => e.id === edgeId);
  if (!target) {
    return {
      nextEdges: workingEdges as LocationEdge[],
      changed: false,
      affectsConsistency: false,
      conflictNotice: null,
    };
  }
  const isReciprocal = (e: LocationEdge) =>
    e.from_location_id === target.to_location_id &&
    e.to_location_id === target.from_location_id;

  const nextDistance =
    patch.distance_meters !== undefined
      ? clampEdgeDistanceMeters(patch.distance_meters, target.distance_meters)
      : undefined;
  const nextSpeed =
    patch.speed_modifier !== undefined
      ? clampEdgeSpeedModifier(patch.speed_modifier, target.speed_modifier)
      : undefined;
  const hasTravelMode = Object.prototype.hasOwnProperty.call(patch, "travel_mode");
  const nextTravelMode = hasTravelMode
    ? normalizeTravelModeInput(patch.travel_mode ?? null)
    : undefined;
  const nextObstacles =
    patch.obstacles !== undefined ? normalizeObstacleList(patch.obstacles) : undefined;
  const nextPrimaryLabel =
    patch.direction_label !== undefined ? patch.direction_label.trim() : undefined;
  const nextReciprocalLabel =
    patch.reciprocal_direction_label !== undefined
      ? patch.reciprocal_direction_label.trim()
      : undefined;

  let changed = false;
  let conflictNotice: string | null = null;
  const nextEdges = workingEdges.map((e) => {
    const isPrimary = e.id === edgeId;
    const isRev = !isPrimary && isReciprocal(e);
    if (!isPrimary && !isRev) return e;

    const updated: LocationEdge = { ...e };
    let itemChanged = false;
    if (nextDistance !== undefined && updated.distance_meters !== nextDistance) {
      updated.distance_meters = nextDistance;
      itemChanged = true;
    }
    if (nextSpeed !== undefined && Math.abs(updated.speed_modifier - nextSpeed) > 1e-6) {
      updated.speed_modifier = nextSpeed;
      itemChanged = true;
    }
    if (hasTravelMode && (updated.travel_mode ?? null) !== nextTravelMode) {
      updated.travel_mode = nextTravelMode ?? null;
      itemChanged = true;
    }
    if (nextObstacles !== undefined) {
      const prevObs = updated.obstacles ?? [];
      if (
        prevObs.length !== nextObstacles.length ||
        prevObs.some((val, idx) => val !== nextObstacles[idx])
      ) {
        updated.obstacles = nextObstacles;
        itemChanged = true;
      }
    }
    if (patch.is_blocked !== undefined && updated.is_blocked !== patch.is_blocked) {
      updated.is_blocked = patch.is_blocked;
      itemChanged = true;
    }
    if (patch.is_secret !== undefined && updated.is_secret !== patch.is_secret) {
      updated.is_secret = patch.is_secret;
      itemChanged = true;
    }
    if (
      patch.distance_mode !== undefined &&
      (updated.distance_mode ?? "flexible") !== patch.distance_mode
    ) {
      updated.distance_mode = patch.distance_mode;
      itemChanged = true;
    }
    if (
      patch.is_vertical !== undefined &&
      Boolean(updated.is_vertical) !== Boolean(patch.is_vertical)
    ) {
      updated.is_vertical = Boolean(patch.is_vertical);
      itemChanged = true;
    }
    if (isPrimary && nextPrimaryLabel && updated.direction_label !== nextPrimaryLabel) {
      updated.direction_label = nextPrimaryLabel;
      itemChanged = true;
    }
    if (isRev && nextReciprocalLabel && updated.direction_label !== nextReciprocalLabel) {
      updated.direction_label = nextReciprocalLabel;
      itemChanged = true;
    }
    const desiredSlot = isPrimary
      ? patch.compass_direction
      : isRev
      ? patch.reciprocal_compass_direction
      : undefined;
    if (desiredSlot !== undefined && updated.compass_direction !== desiredSlot) {
      const slotConflict = workingEdges.some(
        (other) =>
          other.id !== updated.id &&
          other.from_location_id === updated.from_location_id &&
          other.compass_direction === desiredSlot
      );
      if (!slotConflict) {
        updated.compass_direction = desiredSlot;
        itemChanged = true;
      } else {
        conflictNotice = `Port ${desiredSlot} is already occupied — choose an empty port.`;
      }
    }
    if (itemChanged) {
      changed = true;
      return updated;
    }
    return e;
  });

  const affectsConsistency =
    patch.distance_meters !== undefined ||
    patch.distance_mode !== undefined ||
    patch.is_vertical !== undefined ||
    patch.compass_direction !== undefined ||
    patch.reciprocal_compass_direction !== undefined;

  return {
    nextEdges: changed ? nextEdges : (workingEdges as LocationEdge[]),
    changed,
    affectsConsistency,
    conflictNotice,
  };
}

/** Pure permission check for deleting a map edge. */
export function canDeleteEdgePure(
  mode: "editor" | "campaign",
  workingEdges: readonly LocationEdge[],
  edgeId: string
): { allowed: boolean; reason?: string } {
  if (mode !== "editor") {
    return {
      allowed: false,
      reason: "Links can only be deleted in the World Editor.",
    };
  }
  if (!workingEdges.some((e) => e.id === edgeId)) {
    return { allowed: false, reason: "Link no longer exists." };
  }
  return { allowed: true };
}
