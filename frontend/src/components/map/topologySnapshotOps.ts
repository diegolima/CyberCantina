import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../types";
import type { PassageHubCollisionState } from "./MapDialogs";
import { getDefaultMapIconKey, inferMapIconKey } from "./mapIcons";
import {
  containerHasVisitedDescendants,
  isValidContainerDrop,
  validateVisitedAncestorContainment,
} from "./mapValidation";
import { isValidSpatialAnchor } from "./spatialConsistency";
import {
  compassFromVector,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  makeUniqueId,
  OPPOSITE_COMPASS,
  pickCompassSlot,
  syncEdgeLabelsForLocationRename,
  type GraphSnapshot,
} from "./topologyProjection";

export {
  applyAdjustmentsToEdges,
  applyEdgePairPatchToEdges,
  buildBidirectionalEdgePair,
  canDeleteEdgePure,
  normalizeObstacleList,
  normalizeTravelModeInput,
  reassignEdgeCompassSlot,
  resolveDefaultNewEdgeDistance,
  resolveNodeConnectionEndpoint,
  type EdgePairPatch,
} from "./mutations/edgeSnapshotOps";

/** Clear invalid or dangling `anchor_location_id` references after deletes or container moves. */
export function sanitizeSnapshotAnchors(
  containers: readonly LocationContainer[],
  locations: readonly LocationNode[]
): LocationNode[] {
  let changed = false;
  const next = locations.map((loc) => {
    if (!loc.anchor_location_id) return loc;
    const check = isValidSpatialAnchor(
      loc,
      loc.anchor_location_id,
      containers,
      locations
    );
    if (!check.valid) {
      changed = true;
      return { ...loc, anchor_location_id: null };
    }
    return loc;
  });
  return changed ? next : (locations as LocationNode[]);
}

export function canDeleteLocationPure(params: {
  locId: string;
  mode: "editor" | "campaign";
  workingLocations: readonly LocationNode[];
  locationMap: Map<string, LocationNode>;
}): { allowed: boolean; reason?: string } {
  const { locId, mode, workingLocations, locationMap } = params;
  if (workingLocations.length <= 1) {
    return { allowed: false, reason: "Map must keep at least one location." };
  }
  const loc = locationMap.get(locId);
  if (!loc) return { allowed: false };
  if (loc.is_starting_location) {
    return {
      allowed: false,
      reason: "Reassign Starting Location before deleting this location.",
    };
  }
  if (mode === "campaign" && loc.is_visited) {
    return {
      allowed: false,
      reason: "Visited campaign locations cannot be removed.",
    };
  }
  return { allowed: true };
}

export function canDeleteContainerPure(params: {
  contId: string;
  mode: "editor" | "campaign";
  baselineContainerIds: ReadonlySet<string>;
  workingContainers: readonly LocationContainer[];
  workingLocations: readonly LocationNode[];
}): { allowed: boolean; reason?: string } {
  const {
    contId,
    mode,
    baselineContainerIds,
    workingContainers,
    workingLocations,
  } = params;
  if (mode === "campaign") {
    if (baselineContainerIds.has(contId)) {
      return {
        allowed: false,
        reason:
          "Saved containers cannot be removed mid-campaign; rewind to a turn before it existed.",
      };
    }
    if (
      containerHasVisitedDescendants(
        contId,
        workingContainers as LocationContainer[],
        workingLocations as LocationNode[]
      )
    ) {
      return {
        allowed: false,
        reason: "Containers holding visited locations cannot be removed.",
      };
    }
  }
  return { allowed: true };
}

export function canConvertLocationPure(params: {
  locId: string;
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
}): { allowed: boolean; reason?: string } {
  const { locId, locationMap, containerMap } = params;
  const loc = locationMap.get(locId);
  if (!loc) return { allowed: false };
  const parentCont = loc.container_id
    ? containerMap.get(loc.container_id)
    : undefined;
  if (parentCont && parentCont.depth <= 1) {
    return {
      allowed: false,
      reason:
        "Locations inside a Level 1 container are already at the deepest container tier.",
    };
  }
  return { allowed: true };
}

export function canMoveOutToParentPure(params: {
  kind: "location" | "container";
  id: string;
  mode: "editor" | "campaign";
  locationMap: Map<string, LocationNode>;
  containerMap: Map<string, LocationContainer>;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  propContainers: LocationContainer[];
  propLocations: LocationNode[];
}): { allowed: boolean; parentLabel: string; reason?: string } {
  const {
    kind,
    id,
    mode,
    locationMap,
    containerMap,
    workingContainers,
    workingLocations,
    propContainers,
    propLocations,
  } = params;
  const parentContId =
    kind === "location"
      ? locationMap.get(id)?.container_id
      : containerMap.get(id)?.parent_container_id;
  const grandParentId = parentContId
    ? containerMap.get(parentContId)?.parent_container_id ?? null
    : null;
  const parentLabel = grandParentId
    ? containerMap.get(grandParentId)?.name ?? "Parent Container"
    : "World Root";

  const check = isValidContainerDrop({
    draggedKind: kind,
    draggedId: id,
    targetKind: grandParentId ? "container" : "root",
    targetId: grandParentId ?? undefined,
    currentContainerId: grandParentId,
    containers: workingContainers,
    locations: workingLocations,
    campaignMode: mode === "campaign",
    originalContainers: propContainers,
    originalLocations: propLocations,
  });
  return { allowed: check.valid, parentLabel, reason: check.reason };
}

/** Pure snapshot builder for inserting a Passage Hub on a colliding compass port. */
export function computeHubCollisionSnapshot(params: {
  worldId: string;
  st: PassageHubCollisionState;
  hubName: string;
  distanceMeters: number;
  srcLoc: LocationNode;
  tgtLoc: LocationNode;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  locationMap: Map<string, LocationNode>;
  fullMapCoords: Record<string, { x: number; y: number }>;
  occupiedSlotsByLocId: Map<string, Set<CompassDirection>>;
}): { snapshot: GraphSnapshot; hubId: string } {
  const {
    worldId,
    st,
    hubName,
    distanceMeters,
    srcLoc,
    tgtLoc,
    workingContainers,
    workingLocations,
    workingEdges,
    locationMap,
    fullMapCoords,
    occupiedSlotsByLocId,
  } = params;
  const hubAnchorContainerId =
    st.collidingSide === "target"
      ? tgtLoc.container_id ?? null
      : srcLoc.container_id ?? null;

  const hubId = makeUniqueId("new_hub");
  const hubNode: LocationNode = {
    id: hubId,
    world_id: worldId,
    container_id: hubAnchorContainerId,
    is_entry_exit: false,
    name: hubName,
    summary: "Connecting corridor junction.",
    description: "A multi-way transit junction linking adjoining locations and wings.",
    environmental_tags: ["corridor", "junction"],
    is_starting_location: false,
    is_character_starting_location: false,
    is_hub: true,
    is_visited: false,
    props: [],
    ui_x: st.x,
    ui_y: st.y,
    icon: getDefaultMapIconKey("hub"),
  };

  const anchorNode = st.collidingSide === "target" ? tgtLoc : srcLoc;
  const anchorSlot = st.collidingSide === "target" ? st.targetSlot : st.sourceSlot;
  const peerNode = st.collidingSide === "target" ? srcLoc : tgtLoc;
  const existingFwd = workingEdges.find(
    (e) => e.from_location_id === anchorNode.id && e.compass_direction === anchorSlot
  );

  let nextEdges = [...workingEdges];
  const hubOccupied = new Set<CompassDirection>();
  const backToAnchorSlot = OPPOSITE_COMPASS[anchorSlot];
  hubOccupied.add(backToAnchorSlot);

  if (existingFwd) {
    const oldDestId = existingFwd.to_location_id;
    const oldDest = locationMap.get(oldDestId);
    nextEdges = nextEdges.filter(
      (e) =>
        e.id !== existingFwd.id &&
        !(e.from_location_id === oldDestId && e.to_location_id === anchorNode.id)
    );
    nextEdges.push(
      {
        id: makeUniqueId("edge_hub_in"),
        world_id: worldId,
        from_location_id: anchorNode.id,
        to_location_id: hubId,
        direction_label: `To ${hubName}`,
        compass_direction: anchorSlot,
        distance_meters: DEFAULT_INTERIOR_DISTANCE_METERS,
        speed_modifier: 1,
        travel_mode: null,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      },
      {
        id: makeUniqueId("edge_hub_out"),
        world_id: worldId,
        from_location_id: hubId,
        to_location_id: anchorNode.id,
        direction_label: `Return to ${anchorNode.name}`,
        compass_direction: backToAnchorSlot,
        distance_meters: DEFAULT_INTERIOR_DISTANCE_METERS,
        speed_modifier: 1,
        travel_mode: null,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      }
    );

    const slotToOldDest = pickCompassSlot(anchorSlot, hubOccupied);
    hubOccupied.add(slotToOldDest);
    const origRevSlot = OPPOSITE_COMPASS[slotToOldDest];
    nextEdges.push(
      {
        id: makeUniqueId("edge_old_fwd"),
        world_id: worldId,
        from_location_id: hubId,
        to_location_id: oldDestId,
        direction_label:
          existingFwd.direction_label || `To ${oldDest?.name ?? "Wing"}`,
        compass_direction: slotToOldDest,
        distance_meters: existingFwd.distance_meters,
        speed_modifier: existingFwd.speed_modifier ?? 1,
        travel_mode: existingFwd.travel_mode ?? null,
        obstacles: [...(existingFwd.obstacles ?? [])],
        is_blocked: Boolean(existingFwd.is_blocked),
        is_secret: Boolean(existingFwd.is_secret),
      },
      {
        id: makeUniqueId("edge_old_rev"),
        world_id: worldId,
        from_location_id: oldDestId,
        to_location_id: hubId,
        direction_label: `Return to ${hubName}`,
        compass_direction: origRevSlot,
        distance_meters: existingFwd.distance_meters,
        speed_modifier: existingFwd.speed_modifier ?? 1,
        travel_mode: existingFwd.travel_mode ?? null,
        obstacles: [...(existingFwd.obstacles ?? [])],
        is_blocked: Boolean(existingFwd.is_blocked),
        is_secret: Boolean(existingFwd.is_secret),
      }
    );
  } else {
    nextEdges.push(
      {
        id: makeUniqueId("edge_ah"),
        world_id: worldId,
        from_location_id: anchorNode.id,
        to_location_id: hubId,
        direction_label: `To ${hubName}`,
        compass_direction: anchorSlot,
        distance_meters: DEFAULT_INTERIOR_DISTANCE_METERS,
        speed_modifier: 1,
        travel_mode: null,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      },
      {
        id: makeUniqueId("edge_ha"),
        world_id: worldId,
        from_location_id: hubId,
        to_location_id: anchorNode.id,
        direction_label: `Return to ${anchorNode.name}`,
        compass_direction: backToAnchorSlot,
        distance_meters: DEFAULT_INTERIOR_DISTANCE_METERS,
        speed_modifier: 1,
        travel_mode: null,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      }
    );
  }

  const pPeer = fullMapCoords[peerNode.id] ?? { x: 0, y: 0 };
  const rawPeerDir = compassFromVector(pPeer.x - st.x, pPeer.y - st.y);
  const slotToPeer = pickCompassSlot(rawPeerDir, hubOccupied);
  hubOccupied.add(slotToPeer);
  const peerUsed = occupiedSlotsByLocId.get(peerNode.id) ?? new Set();
  const slotFromPeer = pickCompassSlot(OPPOSITE_COMPASS[slotToPeer], peerUsed);
  nextEdges.push(
    {
      id: makeUniqueId("edge_peer_fwd"),
      world_id: worldId,
      from_location_id: hubId,
      to_location_id: peerNode.id,
      direction_label: `To ${peerNode.name}`,
      compass_direction: slotToPeer,
      distance_meters: distanceMeters,
      speed_modifier: 1,
      travel_mode: null,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    },
    {
      id: makeUniqueId("edge_peer_rev"),
      world_id: worldId,
      from_location_id: peerNode.id,
      to_location_id: hubId,
      direction_label: `To ${hubName}`,
      compass_direction: slotFromPeer,
      distance_meters: distanceMeters,
      speed_modifier: 1,
      travel_mode: null,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    }
  );

  const promoteSet = new Set(st.promoteIds ?? []);
  const isHubBoundaryPortal = Boolean(
    hubAnchorContainerId &&
      promoteSet.size > 0 &&
      (st.collidingSide === "target"
        ? (srcLoc.container_id ?? null) !== hubAnchorContainerId
        : (tgtLoc.container_id ?? null) !== hubAnchorContainerId)
  );
  const baseLocations =
    promoteSet.size > 0
      ? workingLocations.map((l) =>
          promoteSet.has(l.id) ? { ...l, is_entry_exit: true } : l
        )
      : workingLocations;

  return {
    hubId,
    snapshot: {
      containers: workingContainers,
      locations: [
        ...baseLocations,
        isHubBoundaryPortal ? { ...hubNode, is_entry_exit: true } : hubNode,
      ],
      edges: nextEdges,
    },
  };
}

/** Pure snapshot builder for grouping two L0 locations into a new Level 1 container. */
export function computeGroupIntoContainerSnapshot(params: {
  worldId: string;
  containerName: string;
  draggedLoc: LocationNode;
  targetLoc: LocationNode;
  parentContainerId: string | null;
  targetPt: { x: number; y: number };
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
}): { snapshot: GraphSnapshot; contId: string } {
  const {
    worldId,
    containerName,
    draggedLoc,
    targetLoc,
    parentContainerId,
    targetPt,
    workingContainers,
    workingLocations,
    workingEdges,
  } = params;
  const contId = makeUniqueId("new_cont");
  const newCont: LocationContainer = {
    id: contId,
    world_id: worldId,
    parent_container_id: parentContainerId,
    depth: 1,
    name: containerName,
    description: `${targetLoc.name} and ${draggedLoc.name}.`,
    environmental_tags: [...(targetLoc.environmental_tags ?? [])],
    lore_nodes: [],
    ui_x: Math.round(targetPt.x),
    ui_y: Math.round(targetPt.y),
    icon: inferMapIconKey({
      kind: "container",
      depth: 1,
      name: containerName,
      tags: targetLoc.environmental_tags ?? [],
    }),
  };
  const nextConts = [...workingContainers, newCont];
  const nextLocs = sanitizeSnapshotAnchors(
    nextConts,
    workingLocations.map((l) =>
      l.id === draggedLoc.id || l.id === targetLoc.id
        ? { ...l, container_id: contId, ui_x: null, ui_y: null }
        : l
    )
  );
  return {
    contId,
    snapshot: { containers: nextConts, locations: nextLocs, edges: workingEdges },
  };
}

/** Pure snapshot builder for moving a location or container into a target container (or World Root). */
export function computeMoveOutSnapshot(params: {
  draggedKind: "location" | "container";
  draggedId: string;
  targetContainerId: string | null;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
}): GraphSnapshot {
  const {
    draggedKind,
    draggedId,
    targetContainerId,
    workingContainers,
    workingLocations,
    workingEdges,
  } = params;
  if (draggedKind === "location") {
    const nextLocs = sanitizeSnapshotAnchors(
      workingContainers,
      workingLocations.map((l) =>
        l.id === draggedId
          ? {
              ...l,
              container_id: targetContainerId,
              is_entry_exit: targetContainerId ? l.is_entry_exit : false,
              ui_x: null,
              ui_y: null,
            }
          : l
      )
    );
    return { containers: workingContainers, locations: nextLocs, edges: workingEdges };
  }
  const nextConts = workingContainers.map((c) =>
    c.id === draggedId
      ? { ...c, parent_container_id: targetContainerId, ui_x: null, ui_y: null }
      : c
  );
  const nextLocs = sanitizeSnapshotAnchors(nextConts, workingLocations);
  return { containers: nextConts, locations: nextLocs, edges: workingEdges };
}

/** Pure snapshot builder for converting a standalone location into a Level 1 container. */
export function computeLocationToContainerSnapshot(params: {
  loc: LocationNode;
  worldId: string;
  mode: "editor" | "campaign";
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  propContainers: LocationContainer[];
  propLocations: LocationNode[];
}):
  | { allowed: true; contId: string; snapshot: GraphSnapshot }
  | { allowed: false; reason: string } {
  const {
    loc,
    worldId,
    mode,
    workingContainers,
    workingLocations,
    workingEdges,
    propContainers,
    propLocations,
  } = params;
  const keepVisitedImmutable = mode === "campaign" && Boolean(loc.is_visited);
  const contId = makeUniqueId("new_cont");
  const newCont: LocationContainer = {
    id: contId,
    world_id: worldId,
    parent_container_id: loc.container_id ?? null,
    depth: 1,
    name: loc.name,
    description: loc.description || loc.summary || "",
    environmental_tags: [...(loc.environmental_tags ?? [])],
    lore_nodes: keepVisitedImmutable
      ? []
      : (loc.lore_nodes ?? []).map((ln) => ({
          ...ln,
          location_id: null,
          container_id: contId,
        })),
    ui_x: loc.ui_x ?? null,
    ui_y: loc.ui_y ?? null,
    icon:
      loc.icon &&
      loc.icon !== getDefaultMapIconKey(loc.is_hub ? "hub" : "location")
        ? loc.icon
        : inferMapIconKey({
            kind: "container",
            depth: 1,
            name: loc.name,
            tags: loc.environmental_tags ?? [],
          }),
  };
  const convertedName = keepVisitedImmutable ? loc.name : `${loc.name} Entrance`;
  const nextLocs = workingLocations.map((l) =>
    l.id === loc.id
      ? {
          ...l,
          container_id: contId,
          is_entry_exit: true,
          name: convertedName,
          lore_nodes: keepVisitedImmutable ? l.lore_nodes : [],
          ui_x: null,
          ui_y: null,
        }
      : l
  );
  const nextEdges = keepVisitedImmutable
    ? workingEdges
    : syncEdgeLabelsForLocationRename(
        workingEdges,
        loc.id,
        loc.name,
        convertedName
      );
  if (mode === "campaign" && loc.is_visited) {
    const checkCont = validateVisitedAncestorContainment(
      propLocations.find((p) => p.id === loc.id)?.container_id,
      propContainers,
      contId,
      [...workingContainers, newCont]
    );
    if (!checkCont.valid) {
      return {
        allowed: false,
        reason: checkCont.reason || "Invalid containment change.",
      };
    }
  }
  return {
    allowed: true,
    contId,
    snapshot: {
      containers: [...workingContainers, newCont],
      locations: nextLocs,
      edges: nextEdges,
    },
  };
}
