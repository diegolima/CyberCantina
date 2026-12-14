import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../types";
import { getDefaultMapIconKey, inferMapIconKey } from "./mapIcons";
import {
  containerHasVisitedDescendants,
  isValidContainerDrop,
  validateVisitedAncestorContainment,
} from "./mapValidation";
import { isValidSpatialAnchor } from "./spatialConsistency";
import {
  makeUniqueId,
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
      loc.icon && loc.icon !== getDefaultMapIconKey("location")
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

export interface ContainerDepthOptionState {
  depth: 1 | 2 | 3 | 4;
  allowed: boolean;
  reason?: string;
}

export interface ContainerDepthOptionsResult {
  minLevel: 1 | 2 | 3 | 4;
  maxLevel: 1 | 2 | 3 | 4;
  hasLore: boolean;
  loreCount: number;
  options: ContainerDepthOptionState[];
  constraintHint: string;
}

const ALL_CONTAINER_DEPTHS: readonly (1 | 2 | 3 | 4)[] = [1, 2, 3, 4];

/** Compute allowed layer levels (L1-L4) for a container from child floor, parent ceiling, and L1 lore guard. */
export function computeContainerDepthOptionsPure(params: {
  container: LocationContainer;
  containers: readonly LocationContainer[];
}): ContainerDepthOptionsResult {
  const { container, containers } = params;
  const directChildren = containers.filter((c) => c.parent_container_id === container.id);
  const maxChildDepth = directChildren.reduce((maxD, c) => Math.max(maxD, c.depth), 0);
  const blockingChildren =
    maxChildDepth > 0 ? directChildren.filter((c) => c.depth === maxChildDepth) : [];
  const minLevel = Math.min(4, maxChildDepth + 1) as 1 | 2 | 3 | 4;

  const parent = container.parent_container_id
    ? containers.find((c) => c.id === container.parent_container_id)
    : undefined;
  const maxLevel = Math.max(1, parent ? parent.depth - 1 : 4) as 1 | 2 | 3 | 4;

  const loreCount = container.lore_nodes?.length ?? 0;
  const hasLore = loreCount > 0;

  const childFloorReason =
    blockingChildren.length > 1
      ? `Contains ${blockingChildren.length} L${maxChildDepth} containers (e.g., "${blockingChildren[0].name}") — lower or move them out first.`
      : blockingChildren.length === 1
      ? `Contains L${maxChildDepth} "${blockingChildren[0].name}" — lower or move it out first.`
      : undefined;
  const parentCeilingReason = parent
    ? `Inside L${parent.depth} "${parent.name}" — move out or raise "${parent.name}" first.`
    : undefined;
  const loreReason = `Remove or relocate this container's ${loreCount} lore ${loreCount === 1 ? "entry" : "entries"} before raising above Level 1.`;

  const options: ContainerDepthOptionState[] = ALL_CONTAINER_DEPTHS.map((d) => {
    if (d === container.depth) {
      return { depth: d, allowed: true };
    }
    if (d < minLevel && childFloorReason) {
      return { depth: d, allowed: false, reason: childFloorReason };
    }
    if (d > maxLevel && parentCeilingReason) {
      return { depth: d, allowed: false, reason: parentCeilingReason };
    }
    if (container.depth === 1 && d > 1 && hasLore) {
      return { depth: d, allowed: false, reason: loreReason };
    }
    return { depth: d, allowed: true };
  });

  let constraintHint: string;
  if (minLevel >= maxLevel) {
    const parts: string[] = [];
    if (blockingChildren.length > 0) parts.push(`child L${maxChildDepth}`);
    if (parent) parts.push(`parent L${parent.depth} "${parent.name}"`);
    constraintHint =
      parts.length > 0
        ? `Locked at L${container.depth} by ${parts.join(" and ")}.`
        : `Locked at L${container.depth}.`;
  } else if (container.depth === 1 && hasLore) {
    constraintHint = loreReason;
  } else if (blockingChildren.length > 0 && parent) {
    constraintHint = `Allowed: L${minLevel}–L${maxLevel} (above L${maxChildDepth} child, inside L${parent.depth} "${parent.name}").`;
  } else if (blockingChildren.length > 0) {
    constraintHint = `Allowed: L${minLevel}–L4 (contains L${maxChildDepth} child container${blockingChildren.length > 1 ? "s" : ""}).`;
  } else if (parent) {
    constraintHint = `Allowed: L1–L${maxLevel} (inside L${parent.depth} "${parent.name}"). Only L1 holds lore & scene ambiance.`;
  } else {
    constraintHint = "Only L1 containers hold Container Lore and inject ambient descriptions into scenes.";
  }

  return { minLevel, maxLevel, hasLore, loreCount, options, constraintHint };
}

/** Pure snapshot builder for updating a container's layer depth and syncing default tier icons. */
export function computeChangeContainerDepthSnapshot(params: {
  contId: string;
  nextDepth: 1 | 2 | 3 | 4;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
}):
  | { allowed: true; snapshot: GraphSnapshot }
  | { allowed: false; reason?: string } {
  const { contId, nextDepth, workingContainers, workingLocations, workingEdges } = params;
  const target = workingContainers.find((c) => c.id === contId);
  if (!target || target.depth === nextDepth) {
    return { allowed: false };
  }
  const check = computeContainerDepthOptionsPure({
    container: target,
    containers: workingContainers,
  });
  const option = check.options.find((o) => o.depth === nextDepth);
  if (!option || !option.allowed) {
    return { allowed: false, reason: option?.reason };
  }
  const oldDefaultIcon = getDefaultMapIconKey("container", target.depth);
  const nextIcon =
    !target.icon || target.icon === oldDefaultIcon
      ? getDefaultMapIconKey("container", nextDepth)
      : target.icon;
  const nextConts = workingContainers.map((c) =>
    c.id === contId ? { ...c, depth: nextDepth, icon: nextIcon } : c
  );
  return {
    allowed: true,
    snapshot: {
      containers: nextConts,
      locations: workingLocations,
      edges: workingEdges,
    },
  };
}
