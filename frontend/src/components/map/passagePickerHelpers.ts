import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
} from "../../types";
import {
  buildRevealedEdgeSetAndPairs,
  computeNonSecretReachableLocationIds,
  isMovementEdgeRevealed,
} from "../../utils/movementHelpers";
import { resolveEffectiveEdgeBlocked } from "../../utils/spatialAccessHelpers";
import { buildContainerBreadcrumb } from "./topologyProjection";

export interface PassageOptionGroup {
  groupLabel: string;
  edges: LocationEdge[];
}

export function isEdgeEffectivelyBlocked(
  edge: Pick<LocationEdge, "from_location_id" | "to_location_id" | "is_blocked">,
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null
): boolean {
  return resolveEffectiveEdgeBlocked(
    edge.from_location_id,
    edge.to_location_id,
    Boolean(edge.is_blocked),
    edgeBlockOverrides
  );
}

export function isEdgeCoveredByOverrides(
  edge: Pick<LocationEdge, "from_location_id" | "to_location_id">,
  overrides: readonly MovementLinkOverride[]
): boolean {
  return overrides.some(
    (ov) =>
      (ov.from_location_id === edge.from_location_id &&
        ov.to_location_id === edge.to_location_id) ||
      (ov.bidirectional !== false &&
        ov.from_location_id === edge.to_location_id &&
        ov.to_location_id === edge.from_location_id)
  );
}

export function isOverrideVisibleInTopology(
  ov: MovementLinkOverride,
  edges: readonly LocationEdge[],
  unlockLore: boolean,
  revealedIds: Set<string>,
  revealedPairs: Set<string>,
  allowedLocationIds?: ReadonlySet<string>
): boolean {
  if (unlockLore) return true;
  const match = edges.filter(
    (e) =>
      (e.from_location_id === ov.from_location_id &&
        e.to_location_id === ov.to_location_id) ||
      (ov.bidirectional !== false &&
        e.from_location_id === ov.to_location_id &&
        e.to_location_id === ov.from_location_id)
  );
  if (match.length === 0) return false;
  return match.every(
    (e) =>
      (!e.is_secret || isMovementEdgeRevealed(e, revealedIds, revealedPairs)) &&
      (!allowedLocationIds ||
        (allowedLocationIds.has(e.from_location_id) &&
          allowedLocationIds.has(e.to_location_id)))
  );
}

export function toggleEdgeInOverrides(
  edge: LocationEdge,
  overrides: readonly MovementLinkOverride[],
  allEdges: readonly LocationEdge[]
): MovementLinkOverride[] {
  const alreadyCovered = isEdgeCoveredByOverrides(edge, overrides);
  if (alreadyCovered) {
    return overrides.filter(
      (ov) =>
        !(
          (ov.from_location_id === edge.from_location_id &&
            ov.to_location_id === edge.to_location_id) ||
          (ov.bidirectional !== false &&
            ov.from_location_id === edge.to_location_id &&
            ov.to_location_id === edge.from_location_id)
        )
    );
  }
  const hasReciprocal = allEdges.some(
    (e) =>
      e.from_location_id === edge.to_location_id &&
      e.to_location_id === edge.from_location_id
  );
  return [
    ...overrides,
    {
      from_location_id: edge.from_location_id,
      to_location_id: edge.to_location_id,
      bidirectional: hasReciprocal,
    },
  ];
}

export function flipOverrideDirectionAt(
  overrides: readonly MovementLinkOverride[],
  index: number
): MovementLinkOverride[] {
  return overrides.map((ov, i) =>
    i === index ? { ...ov, bidirectional: ov.bidirectional === false } : ov
  );
}

export function resolveMatchedEdgeIdsForOverrides(
  overrides: readonly MovementLinkOverride[],
  visibleEdges: readonly LocationEdge[]
): string[] {
  const ids: string[] = [];
  for (const e of visibleEdges) {
    if (isEdgeCoveredByOverrides(e, overrides)) {
      ids.push(e.id);
    }
  }
  return ids;
}

export function groupCandidateEdgesByContainer(
  candidateEdges: readonly LocationEdge[],
  locations: readonly LocationNode[],
  containers: readonly LocationContainer[]
): PassageOptionGroup[] {
  if (candidateEdges.length === 0) return [];
  if (containers.length === 0) {
    return [{ groupLabel: "", edges: [...candidateEdges] }];
  }
  const locById = new Map(locations.map((l) => [l.id, l]));
  const contList = containers as LocationContainer[];
  const groups = new Map<string, LocationEdge[]>();
  for (const edge of candidateEdges) {
    const origin = locById.get(edge.from_location_id);
    const breadcrumb = origin?.container_id
      ? buildContainerBreadcrumb(origin.container_id, contList)
      : "";
    const label = breadcrumb || "World / Uncontained";
    const bucket = groups.get(label);
    if (bucket) bucket.push(edge);
    else groups.set(label, [edge]);
  }
  return Array.from(groups.entries()).map(([groupLabel, edges]) => ({
    groupLabel,
    edges,
  }));
}

export function filterVisiblePassageTopology(args: {
  locations: readonly LocationNode[];
  containers: readonly LocationContainer[];
  edges: readonly LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: readonly string[];
  visitedLocationIds?: readonly string[];
  playerLocationId?: string | null;
  allowedLocationIds?: ReadonlySet<string>;
}): {
  filteredLocations: LocationNode[];
  filteredContainers: LocationContainer[];
  filteredEdges: LocationEdge[];
  revealedIds: Set<string>;
  revealedPairs: Set<string>;
} {
  const {
    locations,
    containers,
    edges,
    unlockLore,
    revealedEdgeIds = [],
    visitedLocationIds = [],
    playerLocationId,
    allowedLocationIds,
  } = args;
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    edges as LocationEdge[],
    [...revealedEdgeIds]
  );
  if (unlockLore) {
    return {
      filteredLocations: [...locations],
      filteredContainers: [...containers],
      filteredEdges: [...edges],
      revealedIds,
      revealedPairs,
    };
  }
  const reachable =
    allowedLocationIds ??
    computeNonSecretReachableLocationIds(
      locations as LocationNode[],
      edges as LocationEdge[],
      {
        revealedEdgeIds: [...revealedEdgeIds],
        visitedLocationIds: [...visitedLocationIds],
        currentLocationId: playerLocationId ?? undefined,
      }
    );
  const filteredLocations = locations.filter((l) => reachable.has(l.id));
  const locIdSet = new Set(filteredLocations.map((l) => l.id));
  const contById = new Map(containers.map((c) => [c.id, c]));
  const visibleContIds = new Set<string>();
  for (const loc of filteredLocations) {
    let cid = loc.container_id ?? null;
    while (cid && !visibleContIds.has(cid)) {
      visibleContIds.add(cid);
      cid = contById.get(cid)?.parent_container_id ?? null;
    }
  }
  const filteredContainers = containers.filter((c) => visibleContIds.has(c.id));
  const filteredEdges = edges.filter(
    (e) =>
      locIdSet.has(e.from_location_id) &&
      locIdSet.has(e.to_location_id) &&
      isMovementEdgeRevealed(e, revealedIds, revealedPairs)
  );
  return {
    filteredLocations,
    filteredContainers,
    filteredEdges,
    revealedIds,
    revealedPairs,
  };
}

export function filterEligiblePassages(args: {
  edges: readonly LocationEdge[];
  onlyBlockedOptions: boolean;
  showOpenEdges: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
}): LocationEdge[] {
  const { edges, onlyBlockedOptions, showOpenEdges, edgeBlockOverrides } = args;
  const blocked: LocationEdge[] = [];
  const open: LocationEdge[] = [];
  for (const e of edges) {
    if (isEdgeEffectivelyBlocked(e, edgeBlockOverrides)) blocked.push(e);
    else open.push(e);
  }
  if (onlyBlockedOptions) return blocked;
  return showOpenEdges || blocked.length === 0 ? [...blocked, ...open] : blocked;
}

export function resolveInspectedPassages(args: {
  baseEdges: readonly LocationEdge[];
  eligibleEdgeIds: ReadonlySet<string>;
  stagedVisible: readonly MovementLinkOverride[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
}): LocationEdge[] {
  const { baseEdges, eligibleEdgeIds, stagedVisible, edgeBlockOverrides } = args;
  const blocked: LocationEdge[] = [];
  const open: LocationEdge[] = [];
  for (const e of baseEdges) {
    if (!eligibleEdgeIds.has(e.id) && !isEdgeCoveredByOverrides(e, stagedVisible)) continue;
    if (isEdgeEffectivelyBlocked(e, edgeBlockOverrides)) blocked.push(e);
    else open.push(e);
  }
  return [...blocked, ...open];
}

export function formatEdgeEndpointLabel(
  edge: LocationEdge,
  locNameById: Readonly<Record<string, string>>,
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null
): string {
  const fromName = locNameById[edge.from_location_id] ?? edge.from_location_id;
  const toName = locNameById[edge.to_location_id] ?? edge.to_location_id;
  const blocked = isEdgeEffectivelyBlocked(edge, edgeBlockOverrides);
  return `${fromName} → ${toName}${blocked ? " (Blocked)" : ""}${edge.is_secret ? " (Secret)" : ""}`;
}
