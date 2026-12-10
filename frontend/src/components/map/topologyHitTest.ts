import type {
  CompassDirection,
  LocationContainer,
  LocationNode,
} from "../../types";
import {
  CONTAINER_HIT_HALF_H,
  CONTAINER_HIT_HALF_W,
  LOCATION_PORT_RADIUS,
  PORT_HIT_RADIUS,
  getContainerPortPoint,
} from "./mapGeometry";
import {
  COMPASS_ANGLES,
  COMPASS_ORDER,
  type ProjectedDepthTopology,
} from "./topologyProjection";

/** Pure world-space hit-test for visible container cards and location nodes. */
export function hitTestTopologyNodeAt(
  wx: number,
  wy: number,
  projectedTopology: Pick<ProjectedDepthTopology, "visibleSupernodes" | "visibleLocations">,
  fullMapCoords: Record<string, { x: number; y: number }>,
  excludeKey?: { kind: "location" | "container"; id: string }
): { kind: "location" | "container"; id: string } | null {
  for (const sn of projectedTopology.visibleSupernodes) {
    if (
      excludeKey?.kind === "container" &&
      excludeKey.id === sn.container.id
    ) {
      continue;
    }
    const pt = fullMapCoords[sn.container.id];
    if (!pt) continue;
    if (
      Math.abs(wx - pt.x) <= CONTAINER_HIT_HALF_W &&
      Math.abs(wy - pt.y) <= CONTAINER_HIT_HALF_H
    ) {
      return { kind: "container", id: sn.container.id };
    }
  }
  for (const loc of projectedTopology.visibleLocations) {
    if (excludeKey?.kind === "location" && excludeKey.id === loc.id) {
      continue;
    }
    const pt = fullMapCoords[loc.id];
    if (!pt) continue;
    const radius = 23;
    if (Math.hypot(wx - pt.x, wy - pt.y) <= radius) {
      return { kind: "location", id: loc.id };
    }
  }
  return null;
}

/**
 * Hit-test compass port dots (on both location nodes and container supernode perimeters)
 * before falling back to card/node body hits (which carry no explicit slot).
 */
export function hitTestTopologyPortAt(
  wx: number,
  wy: number,
  projectedTopology: Pick<ProjectedDepthTopology, "visibleSupernodes" | "visibleLocations">,
  fullMapCoords: Record<string, { x: number; y: number }>,
  excludeKind: "location" | "container",
  excludeId: string,
  portHitRadius: number = PORT_HIT_RADIUS
): { kind: "location" | "container"; id: string; slot?: CompassDirection } | null {
  const hitRadius = portHitRadius + 1;
  for (const loc of projectedTopology.visibleLocations) {
    if (excludeKind === "location" && loc.id === excludeId) continue;
    const pt = fullMapCoords[loc.id];
    if (!pt) continue;
    for (const slot of COMPASS_ORDER) {
      const a = COMPASS_ANGLES[slot];
      const px = pt.x + Math.cos(a) * LOCATION_PORT_RADIUS;
      const py = pt.y + Math.sin(a) * LOCATION_PORT_RADIUS;
      if (Math.hypot(wx - px, wy - py) <= hitRadius) {
        return { kind: "location", id: loc.id, slot };
      }
    }
  }
  for (const sn of projectedTopology.visibleSupernodes) {
    if (excludeKind === "container" && sn.container.id === excludeId) continue;
    const pt = fullMapCoords[sn.container.id];
    if (!pt) continue;
    for (const slot of COMPASS_ORDER) {
      const portPt = getContainerPortPoint(pt, COMPASS_ANGLES[slot]);
      if (Math.hypot(wx - portPt.x, wy - portPt.y) <= hitRadius) {
        return { kind: "container", id: sn.container.id, slot };
      }
    }
  }
  const bodyHit = hitTestTopologyNodeAt(wx, wy, projectedTopology, fullMapCoords, {
    kind: excludeKind,
    id: excludeId,
  });
  return bodyHit ? { kind: bodyHit.kind, id: bodyHit.id } : null;
}

/**
 * Hit-test the 8 compass ports on a single location node during slot reassignment.
 * All compass slots are allowed as multi-edge targets (`blocked: false`).
 */
export function hitTestSameLocationPortAt(
  wx: number,
  wy: number,
  center: { x: number; y: number } | undefined,
  _occupiedSlots: Set<CompassDirection>,
  _fromSlot: CompassDirection,
  portHitRadius: number = PORT_HIT_RADIUS
): { slot: CompassDirection; blocked: boolean } | null {
  if (!center) return null;
  const hitRadius = portHitRadius + 1;
  let bestSlot: CompassDirection | null = null;
  let bestDist = Infinity;
  for (const slot of COMPASS_ORDER) {
    const a = COMPASS_ANGLES[slot];
    const px = center.x + Math.cos(a) * LOCATION_PORT_RADIUS;
    const py = center.y + Math.sin(a) * LOCATION_PORT_RADIUS;
    const d = Math.hypot(wx - px, wy - py);
    if (d <= hitRadius && d < bestDist) {
      bestDist = d;
      bestSlot = slot;
    }
  }
  if (!bestSlot) return null;
  return {
    slot: bestSlot,
    blocked: false,
  };
}

/** Persist a discrete open-canvas node drop with undo support when coordinates changed. */
export function commitCanvasDropCoordinates(params: {
  kind: "location" | "container";
  id: string;
  x: number;
  y: number;
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
  patchLocation: (
    locId: string,
    patch: Partial<LocationNode>,
    pushUndo?: boolean
  ) => void;
  patchContainer: (
    contId: string,
    patch: Partial<LocationContainer>,
    pushUndo?: boolean
  ) => void;
}): boolean {
  const {
    kind,
    id,
    x,
    y,
    locationMap,
    containerMap,
    patchLocation,
    patchContainer,
  } = params;
  const prev =
    kind === "location" ? locationMap.get(id) : containerMap.get(id);
  if (prev && prev.ui_x === x && prev.ui_y === y) {
    return false;
  }
  if (kind === "location") {
    patchLocation(id, { ui_x: x, ui_y: y }, true);
  } else {
    patchContainer(id, { ui_x: x, ui_y: y }, true);
  }
  return true;
}
