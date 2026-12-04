import type {
  CompassDirection,
  EdgeDistanceMode,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import { getDescendantContainerIds } from "../mapValidation";
import {
  COMPASS_ORDER,
  buildContainerBreadcrumb,
  formatDistanceCompact,
  inferCompassDirection,
} from "../topologyProjection";

export type { EdgeDistanceMode };

export const COMPASS_UNIT_VECTORS: Record<
  CompassDirection,
  { x: number; y: number }
> = {
  N: { x: 0, y: 1 },
  NE: { x: Math.SQRT1_2, y: Math.SQRT1_2 },
  E: { x: 1, y: 0 },
  SE: { x: Math.SQRT1_2, y: -Math.SQRT1_2 },
  S: { x: 0, y: -1 },
  SW: { x: -Math.SQRT1_2, y: -Math.SQRT1_2 },
  W: { x: -1, y: 0 },
  NW: { x: -Math.SQRT1_2, y: Math.SQRT1_2 },
};

export const LAMBDA_GEO = 1e6;
export const LAMBDA_LOCK = 1e8;
export const TIKHONOV_EPS = 1e-8;
export const MAX_ACTIVE_SET_ITERS = 8;
export const MAX_RECURSIVE_DEPTH = 12;
export const MAX_COMPASS_SECTOR_DEG = 25; // 8-way compass sector half-width is 22.5° (+2.5° grace)
export const MIN_COMPASS_COS = Math.cos((MAX_COMPASS_SECTOR_DEG * Math.PI) / 180);

export function vectorToCompass(dx: number, dy: number): CompassDirection {
  const angle = Math.atan2(dy, dx);
  const octant = ((Math.round((angle * 8) / (2 * Math.PI)) % 8) + 8) % 8;
  const order: CompassDirection[] = ["E", "NE", "N", "NW", "W", "SW", "S", "SE"];
  return order[octant] ?? "E";
}

/**
 * Format suggested distances for interactive Apply/Use buttons cleanly
 * (`1500` -> `1.5km`, while non-tenth-km values like `1118` stay `1118m`).
 */
export function formatSuggestedDistanceLabel(meters: number): string {
  const safe = Math.max(1, Math.round(meters));
  if (safe < 1000) return `${safe}m`;
  if (safe < 10_000 && safe % 100 !== 0) return `${safe}m`;
  return formatDistanceCompact(safe);
}

export type ConsistencyIssueKind =
  | "distance_mismatch"
  | "triangle_inequality"
  | "compass_conflict"
  | "overconstrained_locked"
  | "asymmetric_pair"
  | "anchor_disconnected"
  | "anchor_invalid";

export interface EdgeConsistencyDiagnostic {
  pairKey: string;
  primaryEdgeId: string;
  reciprocalEdgeId: string | null;
  fromLocationId: string;
  toLocationId: string;
  fromName: string;
  toName: string;
  kind: ConsistencyIssueKind;
  severity: "error" | "warning" | "info";
  currentMeters: number;
  suggestedMeters: number | null;
  longitudinalErrorMeters: number;
  lateralErrorMeters: number;
  message: string;
  shortcutPathNames?: string[];
  shortcutMeters?: number;
  scopeContainerId: string | null;
}

export interface AnchorResolution {
  locationId: string;
  anchorLocationId: string;
  anchorLocationName: string;
  resolvedX: number;
  resolvedY: number;
  offsetMetersX: number;
  offsetMetersY: number;
  viaEdgeId: string | null;
  viaDirection: CompassDirection | null;
  viaDistanceMeters: number | null;
  viaVertical: boolean;
  viaNonEuclidean: boolean;
  outerComponentId: string | null;
  valid: boolean;
  reason?: string;
}

export interface ReconciliationAdjustment {
  edgeId: string;
  reciprocalEdgeId: string | null;
  fromLocationId: string;
  toLocationId: string;
  fromName: string;
  toName: string;
  currentMeters: number;
  proposedMeters: number;
  deltaMeters: number;
  scopeContainerId: string | null;
}

export interface ConsistencyReport {
  scopeContainerId: string | null;
  diagnostics: EdgeConsistencyDiagnostic[];
  diagnosticsByEdgeId: Record<string, EdgeConsistencyDiagnostic>;
  anchorResolutions: Record<string, AnchorResolution>;
  proposedAdjustments: ReconciliationAdjustment[];
  proposedByEdgeId: Record<string, ReconciliationAdjustment>;
  errorCount: number;
  warningCount: number;
  infoCount: number;
}

export interface WorldConsistencySummary {
  totalErrors: number;
  totalWarnings: number;
  totalInfos: number;
  byScope: Array<{
    containerId: string | null;
    label: string;
    report: ConsistencyReport;
  }>;
  allDiagnostics: EdgeConsistencyDiagnostic[];
  allProposedAdjustments: ReconciliationAdjustment[];
}

export interface ConsistencyAnalysisOptions {
  mode?: "editor" | "campaign";
  unlockLore?: boolean;
  revealedEdgeIds?: readonly string[];
  changedEdgeIds?: readonly string[];
}

export function normalizeEdgeDistanceMode(raw: unknown): EdgeDistanceMode {
  if (raw === "locked" || raw === "non_euclidean" || raw === "flexible") {
    return raw;
  }
  return "flexible";
}

export function normalizeEdgeIsVertical(raw: unknown): boolean {
  return Boolean(raw);
}

export function getEffectiveCompass(edge: LocationEdge): CompassDirection {
  if (edge.compass_direction && COMPASS_ORDER.includes(edge.compass_direction)) {
    return edge.compass_direction;
  }
  return inferCompassDirection(null, edge.direction_label);
}

/** Validate whether `anchorLocationId` is a valid external anchor for `location`. */
export function isValidSpatialAnchor(
  location: LocationNode,
  anchorLocationId: string | null | undefined,
  containers: readonly LocationContainer[],
  locations: readonly LocationNode[]
): { valid: boolean; reason?: string } {
  const cleaned = typeof anchorLocationId === "string" ? anchorLocationId.trim() : "";
  if (!cleaned) {
    return { valid: true };
  }
  if (!location.container_id) {
    return {
      valid: false,
      reason: "Top-level (World Root) locations cannot be externally anchored.",
    };
  }
  if (cleaned === location.id) {
    return { valid: false, reason: "A location cannot anchor to itself." };
  }
  const target = locations.find((l) => l.id === cleaned);
  if (!target) {
    return { valid: false, reason: "Anchor target location no longer exists." };
  }
  const ownSubtree = getDescendantContainerIds(
    location.container_id,
    containers as LocationContainer[]
  );
  if (target.container_id && ownSubtree.has(target.container_id)) {
    return {
      valid: false,
      reason: "Anchor target must sit outside the location's owning container.",
    };
  }
  return { valid: true };
}

export interface AnchorCandidateGroup {
  connected: Array<{ location: LocationNode; breadcrumb: string; edge: LocationEdge }>;
  other: Array<{ location: LocationNode; breadcrumb: string }>;
}

/** Return valid external anchor candidates for a containerized location, connected portals first. */
export function getValidAnchorCandidates(
  location: LocationNode,
  containers: readonly LocationContainer[],
  locations: readonly LocationNode[],
  edges: readonly LocationEdge[]
): AnchorCandidateGroup {
  if (!location.container_id) {
    return { connected: [], other: [] };
  }
  const ownSubtree = getDescendantContainerIds(
    location.container_id,
    containers as LocationContainer[]
  );
  const directEdgeByOtherId = new Map<string, LocationEdge>();
  for (const e of edges) {
    if (e.from_location_id === location.id && !directEdgeByOtherId.has(e.to_location_id)) {
      directEdgeByOtherId.set(e.to_location_id, e);
    } else if (e.to_location_id === location.id && !directEdgeByOtherId.has(e.from_location_id)) {
      directEdgeByOtherId.set(e.from_location_id, e);
    }
  }

  const connected: AnchorCandidateGroup["connected"] = [];
  const other: AnchorCandidateGroup["other"] = [];

  for (const cand of locations) {
    if (cand.id === location.id) continue;
    if (cand.container_id && ownSubtree.has(cand.container_id)) continue;
    const breadcrumb = buildContainerBreadcrumb(
      cand.container_id,
      containers as LocationContainer[]
    );
    const directEdge = directEdgeByOtherId.get(cand.id);
    if (directEdge) {
      connected.push({ location: cand, breadcrumb, edge: directEdge });
    } else {
      other.push({ location: cand, breadcrumb });
    }
  }

  connected.sort((a, b) => a.location.name.localeCompare(b.location.name));
  other.sort((a, b) =>
    `${a.breadcrumb}:${a.location.name}`.localeCompare(
      `${b.breadcrumb}:${b.location.name}`
    )
  );
  return { connected, other };
}


export function getContainerAncestors(
  containerId: string | null | undefined,
  contById: Map<string, LocationContainer>
): string[] {
  const chain: string[] = [];
  let curr = containerId ?? null;
  const seen = new Set<string>();
  while (curr && contById.has(curr) && !seen.has(curr)) {
    seen.add(curr);
    chain.push(curr);
    curr = contById.get(curr)!.parent_container_id ?? null;
  }
  return chain;
}

/** Find lowest common ancestor container ID enclosing both container A and container B (null = World Root). */
export function findLowestCommonContainer(
  contIdA: string | null | undefined,
  contIdB: string | null | undefined,
  contById: Map<string, LocationContainer>
): string | null {
  const ancA = new Set(getContainerAncestors(contIdA, contById));
  for (const cand of getContainerAncestors(contIdB, contById)) {
    if (ancA.has(cand)) return cand;
  }
  return null;
}

export function longitudinalTolerance(meters: number): number {
  return Math.max(5, 0.05 * Math.max(1, meters));
}

export function lateralTolerance(meters: number): number {
  return Math.max(10, 0.1 * Math.max(1, meters));
}


export interface ImpliedEdgeGeometry {
  distanceMeters: number;
  compassDirection: CompassDirection;
  dx: number;
  dy: number;
}


export interface ExistingLinkSuggestion {
  distanceMeters: number;
  sourceCompass: CompassDirection;
  targetCompass: CompassDirection;
  resolvedSourceSlot: CompassDirection;
  sourceWasOccupied: boolean;
  sourceChangedFromDragged: boolean;
  resolvedTargetSlot: CompassDirection;
  targetWasOccupied: boolean;
  fromGeometry: true;
}
